"""rds_cutover.py freeze/unfreeze restores exactly what it found; invoke never hides errors."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import rds_cutover as rc

DB_ENV = {"Variables": {"AURORA_CLUSTER_ARN": "arn"}}


class _Paginator:
    def __init__(self, pages):
        self._pages = pages

    def paginate(self, **kwargs):
        return self._pages(**kwargs)


class FakeLambda:
    def __init__(self):
        self.env = {
            "clouder-prod-collector-api": DB_ENV,
            "clouder-prod-worker": {"Variables": {"DB_BACKEND": "data_api"}},
            "clouder-prod-telemetry": {"Variables": {"FIREHOSE": "x"}},
            "clouder-prod-db-migration": DB_ENV,
            "other-app": DB_ENV,
        }
        self.reserved = {"clouder-prod-worker": 5}
        self.esms = {"clouder-prod-worker": {"u1": "Enabled", "u2": "Disabled"}}
        self.fail_concurrency = {"clouder-prod-collector-api"}

    def get_paginator(self, op):
        if op == "list_functions":
            names = list(self.env)
            return _Paginator(lambda: [{"Functions": [{"FunctionName": n} for n in names]}])
        return _Paginator(
            lambda FunctionName: [
                {
                    "EventSourceMappings": [
                        {"UUID": u, "State": st}
                        for u, st in self.esms.get(FunctionName, {}).items()
                    ]
                }
            ]
        )

    def get_function_configuration(self, FunctionName):
        return {"Environment": self.env[FunctionName]}

    def get_function_concurrency(self, FunctionName):
        value = self.reserved.get(FunctionName)
        return {} if value is None else {"ReservedConcurrentExecutions": value}

    def put_function_concurrency(self, FunctionName, ReservedConcurrentExecutions):
        if FunctionName in self.fail_concurrency:
            raise RuntimeError("provisioned concurrency")
        self.reserved[FunctionName] = ReservedConcurrentExecutions

    def delete_function_concurrency(self, FunctionName):
        self.reserved.pop(FunctionName, None)

    def update_event_source_mapping(self, UUID, Enabled):
        for mappings in self.esms.values():
            if UUID in mappings:
                mappings[UUID] = "Enabled" if Enabled else "Disabled"


class FakeSfn:
    def get_paginator(self, op):
        return _Paginator(
            lambda: [
                {
                    "stateMachines": [
                        {"name": "clouder-prod-backfill", "stateMachineArn": "arn:bf"},
                        {"name": "elsewhere", "stateMachineArn": "arn:x"},
                    ]
                }
            ]
        )

    def list_executions(self, stateMachineArn, statusFilter):
        assert statusFilter == "RUNNING"
        return {"executions": [{"name": "run-1"}] if stateMachineArn == "arn:bf" else []}


def test_freeze_then_unfreeze_round_trip(tmp_path, capsys) -> None:
    lam, state = FakeLambda(), tmp_path / "freeze.json"
    lam.reserved["clouder-prod-telemetry"] = 2

    assert rc.freeze(lam, FakeSfn(), state, wait=0) == 1  # collector-api's put failed

    recorded = json.loads(state.read_text())
    assert recorded["functions"] == {
        "clouder-prod-collector-api": {"reserved": None, "esms": []},
        "clouder-prod-worker": {
            "reserved": 5,
            "esms": [{"uuid": "u1", "state": "Enabled"}, {"uuid": "u2", "state": "Disabled"}],
        },
    }
    assert recorded["skipped"] == ["clouder-prod-telemetry"]
    assert lam.reserved == {"clouder-prod-worker": 0, "clouder-prod-telemetry": 2}
    assert lam.esms["clouder-prod-worker"] == {"u1": "Disabled", "u2": "Disabled"}
    out = capsys.readouterr().out
    assert "FAILED clouder-prod-collector-api concurrency" in out
    assert "clouder-prod-backfill: run-1" in out

    # A second freeze must never overwrite the original state.
    assert rc.freeze(lam, FakeSfn(), state, wait=0) == 1
    assert json.loads(state.read_text()) == recorded

    lam.reserved["clouder-prod-collector-api"] = 0  # as if Terraform had touched it
    assert rc.unfreeze(lam, state) == 0
    assert lam.reserved == {"clouder-prod-worker": 5, "clouder-prod-telemetry": 2}
    assert lam.esms["clouder-prod-worker"] == {"u1": "Enabled", "u2": "Disabled"}


class FakeInvoke:
    def __init__(self, responses):
        self.responses, self.payloads = responses, []

    def invoke(self, FunctionName, Payload):
        payload = json.loads(Payload)
        self.payloads.append(payload)
        body, error = self.responses[payload["action"]]
        out = {"Payload": io.BytesIO(json.dumps(body).encode())}
        return {**out, "FunctionError": "Unhandled"} if error else out


FINISH_OK = {"status": "ok", "sequences": 2, "tables": {"a": [3, 3]}, "mismatches": []}


@pytest.mark.parametrize(
    ("table", "finish", "code"),
    [
        (({"status": "ok", "rows": 3, "seconds": 1.0}, False), (FINISH_OK, False), 0),
        (({"errorMessage": "Task timed out"}, True), (FINISH_OK, False), 1),
        (
            ({"status": "ok", "rows": 3, "seconds": 1.0}, False),
            ({**FINISH_OK, "status": "mismatch", "tables": {"a": [3, 2]}}, False),
            1,
        ),
    ],
)
def test_clone_fails_on_any_error_or_mismatch(table, finish, code, capsys) -> None:
    prepared = {"status": "ok", "revision": ["52"], "tables": [{"table": "a", "bytes": 10}]}
    lam = FakeInvoke(
        {"clone_prepare": (prepared, False), "clone_table": table, "clone_finish": finish}
    )
    assert rc.clone(lam, "fn", workers=2) == code
    assert [p["action"] for p in lam.payloads] == ["clone_prepare", "clone_table", "clone_finish"]
    if table[1]:
        assert "Task timed out" in capsys.readouterr().out


def test_bootstrap_sql_is_rerunnable() -> None:
    creates = [sql for sql in rc.BOOTSTRAP_SQL if "CREATE ROLE" in sql]
    assert creates and all("IF NOT EXISTS" in sql for sql in creates)
    assert "GRANT rds_superuser TO clouder_migrator" in rc.BOOTSTRAP_SQL

"""Operator driver for the Aurora → RDS cutover (spec 2026-12-12-rds-migration-design.md, 4-6).

Runs locally with the operator's AWS credentials:

    PYTHONPATH=src .venv/bin/python scripts/rds_cutover.py bootstrap
    PYTHONPATH=src .venv/bin/python scripts/rds_cutover.py freeze --state freeze.json
    PYTHONPATH=src .venv/bin/python scripts/rds_cutover.py clone [--workers N]
    PYTHONPATH=src .venv/bin/python scripts/rds_cutover.py counts
    PYTHONPATH=src .venv/bin/python scripts/rds_cutover.py unfreeze --state freeze.json
    PYTHONPATH=src .venv/bin/python scripts/rds_cutover.py revoke-superuser

bootstrap / revoke-superuser connect to RDS as the master user (TLS verify-full). freeze
stops every DB-touching `clouder-prod-*` Lambda (reserved concurrency 0, event source
mappings off) after writing their previous state to --state; unfreeze puts it back. clone and
counts invoke the migration Lambda's clone actions (collector/db_clone.py).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from create_agent_reader import role_sql

ROOT = Path(__file__).resolve().parents[1]
CA_BUNDLE = ROOT / "src/collector/certs/rds-us-east-1-bundle.pem"
INSTANCE = "clouder-prod-postgres"
DB_NAME = "clouder"
PREFIX = "clouder-prod-"
MIGRATION_FN = "clouder-prod-db-migration"
DB_ENV_KEYS = ("AURORA_CLUSTER_ARN", "DB_BACKEND")
ACTIVE = ("Enabled", "Enabling")


def _create_role(name: str) -> str:
    return (
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{name}') THEN"
        f" CREATE ROLE {name} LOGIN; END IF; END $$"
    )


# Spec section 4; every statement is safe to re-run.
BOOTSTRAP_SQL = [
    _create_role("clouder_migrator"),
    "GRANT rds_iam TO clouder_migrator",
    f"GRANT CREATE, CONNECT, TEMP ON DATABASE {DB_NAME} TO clouder_migrator",
    "GRANT ALL ON SCHEMA public TO clouder_migrator",
    # As master, so migration 49's CREATE EXTENSION IF NOT EXISTS is a no-op for the migrator.
    "CREATE EXTENSION IF NOT EXISTS vector",
    _create_role("clouder_app"),
    "GRANT clouder_migrator TO clouder_app",  # the runtime inherits the owner's rights
    "GRANT rds_iam TO clouder_app",
    # Clone only (session_replication_role); `revoke-superuser` takes it back.
    "GRANT rds_superuser TO clouder_migrator",
    # Migration 41 raises unless clouder_agent_ro exists (the migrator cannot create roles);
    # create_agent_reader.py --rds sets its password later.
    *role_sql(),
]


def master_connect() -> Any:
    import boto3
    import psycopg

    instance = boto3.client("rds").describe_db_instances(DBInstanceIdentifier=INSTANCE)[
        "DBInstances"
    ][0]
    secret = json.loads(
        boto3.client("secretsmanager").get_secret_value(
            SecretId=instance["MasterUserSecret"]["SecretArn"]
        )["SecretString"]
    )
    return psycopg.connect(
        host=instance["Endpoint"]["Address"],
        port=instance["Endpoint"]["Port"],
        dbname=DB_NAME,
        user=secret["username"],
        password=secret["password"],
        sslmode="verify-full",
        sslrootcert=str(CA_BUNDLE),
        autocommit=True,
    )


def run_sql(statements: list[str]) -> None:
    with master_connect() as conn:
        for statement in statements:
            print(" ".join(statement.split()))
            conn.execute(statement)
    print("done")


def _try(errors: list[str], label: str, call: Callable[..., Any], **kwargs: Any) -> None:
    try:
        call(**kwargs)
    except Exception as exc:  # report and go on: one stuck function must not block the rest
        errors.append(f"{label}: {exc}")
        print(f"  FAILED {label}: {exc}")


def _pages(client: Any, operation: str, key: str, **kwargs: Any) -> list[dict[str, Any]]:
    return [
        item for page in client.get_paginator(operation).paginate(**kwargs) for item in page[key]
    ]


def freeze(lam: Any, sfn: Any, state_path: Path, wait: int) -> int:
    if state_path.exists():
        print(f"{state_path} exists: refusing to overwrite the recorded state")
        return 1
    functions: dict[str, Any] = {}
    skipped: list[str] = []
    for fn in _pages(lam, "list_functions", "Functions"):
        name = fn["FunctionName"]
        if not name.startswith(PREFIX) or name == MIGRATION_FN:
            continue
        env = lam.get_function_configuration(FunctionName=name).get("Environment", {})
        if not set(DB_ENV_KEYS) & set(env.get("Variables", {})):
            skipped.append(name)  # no DB: keeps running, so no events are lost
            continue
        mappings = _pages(
            lam, "list_event_source_mappings", "EventSourceMappings", FunctionName=name
        )
        functions[name] = {
            "reserved": lam.get_function_concurrency(FunctionName=name).get(
                "ReservedConcurrentExecutions"
            ),
            "esms": [{"uuid": m["UUID"], "state": m["State"]} for m in mappings],
        }
    # State first, and never over an earlier one: it is the only record of what to restore.
    with state_path.open("x") as fh:
        json.dump({"functions": functions, "skipped": skipped}, fh, indent=2)

    errors: list[str] = []
    for name, rec in functions.items():
        for m in rec["esms"]:
            if m["state"] in ACTIVE:
                _try(
                    errors,
                    f"{name} esm {m['uuid']}",
                    lam.update_event_source_mapping,
                    UUID=m["uuid"],
                    Enabled=False,
                )
        _try(
            errors,
            f"{name} concurrency",
            lam.put_function_concurrency,
            FunctionName=name,
            ReservedConcurrentExecutions=0,
        )

    running = [
        f"{machine['name']}: {execution['name']}"
        for machine in _pages(sfn, "list_state_machines", "stateMachines")
        if machine["name"].startswith(PREFIX)
        for execution in sfn.list_executions(
            stateMachineArn=machine["stateMachineArn"], statusFilter="RUNNING"
        )["executions"]
    ]
    print(f"frozen {len(functions)} functions, state in {state_path}")
    print(f"skipped (no DB env): {', '.join(skipped) or '-'}")
    for line in running:
        print(f"WARNING running Step Functions execution: {line}")
    # Invocations already in flight keep writing; outwait the longest Lambda timeout.
    for left in range(wait, 0, -60):
        print(f"waiting for in-flight invocations: {left} s left")
        time.sleep(min(60, left))
    if errors:
        print(f"{len(errors)} errors, see above")
    return 1 if errors else 0


def unfreeze(lam: Any, state_path: Path) -> int:
    state = json.loads(state_path.read_text())
    errors: list[str] = []
    for name, rec in state["functions"].items():
        if rec["reserved"] is None:
            _try(errors, f"{name} concurrency", lam.delete_function_concurrency, FunctionName=name)
        else:
            _try(
                errors,
                f"{name} concurrency",
                lam.put_function_concurrency,
                FunctionName=name,
                ReservedConcurrentExecutions=rec["reserved"],
            )
        for m in rec["esms"]:
            if m["state"] in ACTIVE:
                _try(
                    errors,
                    f"{name} esm {m['uuid']}",
                    lam.update_event_source_mapping,
                    UUID=m["uuid"],
                    Enabled=True,
                )
    print(f"restored {len(state['functions'])} functions from {state_path}; {len(errors)} errors")
    return 1 if errors else 0


def invoke(lam: Any, function: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = lam.invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    raw = response["Payload"].read()
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        body = {"raw": raw.decode(errors="replace")}
    if response.get("FunctionError"):
        return {"status": "error", "message": f"FunctionError {response['FunctionError']}: {body}"}
    return body if isinstance(body, dict) else {"status": "error", "message": str(body)}


def report(result: dict[str, Any]) -> int:
    if result.get("status") not in ("ok", "mismatch"):
        print(json.dumps(result, indent=2))
        return 1
    for table, (source, target) in sorted(result["tables"].items()):
        flag = "" if source == target else "  MISMATCH"
        print(f"{table:<40} {source:>10} {target:>10}{flag}")
    print(f"sequences set: {result['sequences']}; verification: {result['status']}")
    return 0 if result["status"] == "ok" else 1


def clone(lam: Any, function: str, workers: int) -> int:
    prepared = invoke(lam, function, {"action": "clone_prepare"})
    if prepared.get("status") != "ok":
        print(json.dumps(prepared, indent=2))
        return 1
    tables = prepared["tables"]  # biggest first
    print(f"prepared (revision {prepared['revision']}): {len(tables)} tables")
    failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(invoke, lam, function, {"action": "clone_table", "table": t["table"]}): t
            for t in tables
        }
        for future in as_completed(futures):
            t, r = futures[future], future.result()
            print(
                f"{t['table']:<40} {t['bytes'] / 1e6:>9.1f} MB {r.get('rows', '-'):>10} rows"
                f" {r.get('seconds', '-'):>7} s  {r.get('status')} {r.get('message', '')}"
            )
            failed += r.get("status") != "ok"
    code = report(invoke(lam, function, {"action": "clone_finish"}))
    return 1 if failed else code


def migration_function() -> str:
    try:
        out = subprocess.run(
            ["terraform", "output", "-raw", "migration_lambda_function_name"],
            cwd=ROOT / "infra",
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return MIGRATION_FN
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else MIGRATION_FN


def lambda_client(workers: int = 1) -> Any:
    import boto3
    from botocore.config import Config

    # No retries, ever: a CLI read-timeout retry once ran a migration twice (2026-12-12).
    config = Config(
        read_timeout=910, retries={"max_attempts": 0}, max_pool_connections=max(10, workers)
    )
    return boto3.client("lambda", config=config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aurora → RDS cutover driver")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bootstrap")
    sub.add_parser("revoke-superuser")
    for name in ("freeze", "unfreeze"):
        sub.add_parser(name).add_argument("--state", type=Path, required=True)
    sub.choices["freeze"].add_argument("--wait", type=int, default=900, help="0 skips the wait")
    sub.add_parser("clone").add_argument("--workers", type=int, default=1)
    sub.add_parser("counts")
    args = parser.parse_args(argv)

    if args.cmd == "bootstrap":
        run_sql(BOOTSTRAP_SQL)
        return 0
    if args.cmd == "revoke-superuser":
        run_sql(["REVOKE rds_superuser FROM clouder_migrator"])
        return 0
    if args.cmd in ("freeze", "unfreeze"):
        import boto3

        lam = boto3.client("lambda")
        if args.cmd == "unfreeze":
            return unfreeze(lam, args.state)
        return freeze(lam, boto3.client("stepfunctions"), args.state, args.wait)
    function = migration_function()
    if args.cmd == "clone":
        return clone(lambda_client(args.workers), function, args.workers)
    return report(invoke(lambda_client(), function, {"action": "clone_finish"}))


if __name__ == "__main__":
    sys.exit(main())

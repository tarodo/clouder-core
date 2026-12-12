"""psycopg drop-in for DataAPIClient on RDS PostgreSQL (ADR-0032).

Mirrors the Data API: results come back in its value forms (callers parse
strings), parameters are bound the way it binds them, and a call without a
transaction id runs on another connection than any open transaction.
"""

from __future__ import annotations

import functools
import json
import os
import re
import threading
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

import psycopg
from psycopg.abc import Buffer
from psycopg.adapt import AdaptersMap, Loader
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Json
from psycopg.types.numeric import Int8BinaryDumper, Int8Dumper
from psycopg.types.string import StrBinaryDumperVarchar, StrDumperVarchar, TextLoader

from .data_api import DataAPIClient
from .logging_utils import log_event

Conn = psycopg.Connection[DictRow]
T = TypeVar("T")

CA_BUNDLE = Path(__file__).parent / "certs" / "rds-us-east-1-bundle.pem"
_MAX_IDLE = 4
# The Data API's limits: a call stops at 45 s, an idle transaction expires after 3 min.
_OPTIONS = (
    "-c TimeZone=UTC -c statement_timeout=45000 "
    "-c idle_in_transaction_session_timeout=180000 -c idle_session_timeout=300000"
)
_PARAM = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")
_json_dumps = functools.partial(json.dumps, ensure_ascii=False, separators=(",", ":"))


def _fraction(text: str) -> str:
    """The Data API's fraction: dropped when zero, else padded to 3 or 6 digits."""
    head, _, frac = text.partition(".")
    if not frac.strip("0"):
        return head
    return f"{head}.{frac.ljust(3 if len(frac) <= 3 else 6, '0')}"


class _TimestampLoader(Loader):
    # The session runs in UTC, so a timestamptz always ends in "+00".
    def load(self, data: Buffer) -> str:
        return _fraction(bytes(data).decode().removesuffix("+00"))


_ADAPTERS = AdaptersMap(psycopg.adapters)
for _name in ("timestamp", "timestamptz", "time"):
    _ADAPTERS.register_loader(_name, _TimestampLoader)
for _name in ("date", "numeric", "json", "jsonb", "uuid"):
    _ADAPTERS.register_loader(_name, TextLoader)
# The Data API binds str as varchar (JDBC setString) and int as bigint (longValue).
_ADAPTERS.register_dumper(str, StrDumperVarchar)
_ADAPTERS.register_dumper(str, StrBinaryDumperVarchar)
_ADAPTERS.register_dumper(int, Int8Dumper)
_ADAPTERS.register_dumper(int, Int8BinaryDumper)


def _to_pyformat(sql: str) -> str:
    return _PARAM.sub(r"%(\1)s", sql.replace("%", "%%"))


def _param(value: Any) -> Any:
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)  # Data API typeHint=TIMESTAMP
    if isinstance(value, (dict, list)):
        return Json(value, dumps=_json_dumps)
    if value is None or isinstance(value, (str, int, float, Decimal, date)):
        return value
    return str(value)  # DataAPIClient sends anything else as stringValue


def _params(params: Mapping[str, Any] | None) -> dict[str, Any]:
    return {name: _param(value) for name, value in (params or {}).items()}


@functools.cache
def _rds() -> Any:
    import boto3

    return boto3.client("rds")


def _iam_params() -> dict[str, Any]:
    host, user = os.environ["DB_HOST"], os.environ["DB_USER"]
    port = int(os.environ.get("DB_PORT", "5432"))
    token = _rds().generate_db_auth_token(
        DBHostname=host, Port=port, DBUsername=user, Region=os.environ["AWS_REGION"]
    )
    return {
        "host": host,
        "port": port,
        "dbname": os.environ["DB_NAME"],
        "user": user,
        "password": token,
        "sslmode": "verify-full",
        "sslrootcert": str(CA_BUNDLE),
    }


# Subclasses DataAPIClient so the call sites annotated with it type-check unchanged.
class PgClient(DataAPIClient):
    """`PgClient()` connects with IAM from DB_HOST/DB_PORT/DB_NAME/DB_USER;
    `PgClient(dsn)` connects to a plain DSN (tests, scripts)."""

    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn
        self._lock = threading.Lock()
        self._shared: Conn | None = None
        self._idle: list[Conn] = []
        self._tx: dict[str, Conn] = {}

    def execute(
        self,
        sql: str,
        params: Mapping[str, Any] | None = None,
        transaction_id: str | None = None,
    ) -> list[dict[str, Any]]:
        query, args = _to_pyformat(sql), _params(params)

        def run(conn: Conn) -> list[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(query, args)
                return cur.fetchall() if cur.description else []

        return self._call(transaction_id, run)

    def batch_execute(
        self,
        sql: str,
        parameter_sets: Iterable[Mapping[str, Any]],
        transaction_id: str | None = None,
    ) -> None:
        query, sets = _to_pyformat(sql), [_params(p) for p in parameter_sets]
        if not sets:
            return

        def run(conn: Conn) -> None:
            with conn.cursor() as cur:
                cur.executemany(query, sets)

        self._call(transaction_id, run)

    def begin_transaction(self) -> str:
        with self._lock:
            conn = self._idle.pop() if self._idle else None
        conn = conn or self._open()
        try:
            conn.execute("BEGIN")
        except psycopg.OperationalError as exc:
            if not conn.closed:
                raise
            _log_reconnect("begin", exc)
            conn = self._open()
            conn.execute("BEGIN")
        transaction_id = str(uuid.uuid4())
        with self._lock:
            self._tx[transaction_id] = conn
        return transaction_id

    def commit_transaction(self, transaction_id: str) -> None:
        self._finish(transaction_id, "COMMIT")

    def rollback_transaction(self, transaction_id: str) -> None:
        self._finish(transaction_id, "ROLLBACK")

    @contextmanager
    def transaction(self) -> Iterator[str]:
        transaction_id = self.begin_transaction()
        try:
            yield transaction_id
        except Exception:
            self.rollback_transaction(transaction_id)
            raise
        # Outside the try: a failed COMMIT (e.g. a deferred unique) has already ended
        # the transaction, and a rollback would hide its error behind a KeyError.
        self.commit_transaction(transaction_id)

    def _open(self) -> Conn:
        return psycopg.connect(
            self._dsn or "",
            autocommit=True,
            connect_timeout=10,  # fail fast, not at the Lambda timeout
            row_factory=dict_row,
            context=_ADAPTERS,
            # No server-side prepared statements: a migration that changes a table
            # would break a warm container's cached plans ("cached plan must not
            # change result type").
            prepare_threshold=None,
            options=_OPTIONS,
            application_name=os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "clouder"),
            **({} if self._dsn else _iam_params()),
        )

    def _shared_conn(self, broken: Conn | None = None) -> Conn:
        with self._lock:
            if self._shared is None or self._shared is broken:
                self._shared = self._open()
            return self._shared

    def _call(self, transaction_id: str | None, run: Callable[[Conn], T]) -> T:
        if transaction_id:
            with self._lock:
                conn = self._tx[transaction_id]
            return run(conn)  # never retried: the transaction died with the connection
        conn = self._shared_conn()
        try:
            return run(conn)
        except psycopg.OperationalError as exc:
            if not conn.closed:
                raise
            _log_reconnect("autocommit", exc)
            return run(self._shared_conn(broken=conn))

    def _finish(self, transaction_id: str, sql: str) -> None:
        with self._lock:
            conn = self._tx.pop(transaction_id)
        try:
            status = conn.execute(sql).statusmessage
        except BaseException:
            conn.close()
            raise
        with self._lock:
            pooled = len(self._idle) < _MAX_IDLE
            if pooled:
                self._idle.append(conn)
        if not pooled:
            conn.close()
        # Postgres answers COMMIT of an aborted transaction with ROLLBACK, silently.
        if sql == "COMMIT" and status == "ROLLBACK":
            raise psycopg.errors.InFailedSqlTransaction("COMMIT rolled back an aborted transaction")


def _log_reconnect(phase: str, exc: Exception) -> None:
    log_event(
        "WARNING",
        "db_reconnect",
        phase=phase,
        error_type=type(exc).__name__,
        error_message=str(exc),
    )

"""Aurora → RDS data clone for the cutover (ADR-0032; spec 2026-12-12 section 5).

Runs in the migration Lambda (inside the VPC): the source is Aurora, the target RDS. Each
action is one Lambda invoke, driven by scripts/rds_cutover.py. Plain psycopg, no Data API.
"""

from __future__ import annotations

import select
import time
from collections.abc import Callable
from typing import Any

import psycopg
from psycopg import sql
from psycopg.abc import Buffer
from psycopg.copy import LibpqWriter

from .logging_utils import log_event

Connect = Callable[[], psycopg.Connection[Any]]


class _DrainingWriter(LibpqWriter):
    """Sends each COPY chunk before taking the next.

    psycopg flushes COPY writes only on macOS (PREFER_FLUSH). On Linux, when the target takes
    data slower than the source sends it, libpq's output buffer grows without bound: the
    2026-12-12 rehearsal filled the 1 GB Lambda on source_entities and timed out.
    """

    def write(self, data: Buffer) -> None:
        super().write(data)
        pgconn = self.connection.pgconn
        while pgconn.flush():  # libpq: wait for read or write, consume input, flush again
            readable, _, _ = select.select([pgconn.socket], [pgconn.socket], [])
            if readable:
                pgconn.consume_input()


_TABLES_SQL = """
    SELECT c.relname, pg_total_relation_size(c.oid)
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname <> 'alembic_version'
    ORDER BY 2 DESC, 1
"""

_COLUMNS_SQL = """
    SELECT a.attname, a.attgenerated <> '' FROM pg_attribute a
    WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped
    ORDER BY a.attnum
"""

_SETVAL_SQL = "SELECT setval(%s::regclass, %s, true)"


def _tables(conn: psycopg.Connection[Any]) -> list[tuple[str, int]]:
    return [(r[0], int(r[1])) for r in conn.execute(_TABLES_SQL)]


def _versions(conn: psycopg.Connection[Any]) -> list[str]:
    return sorted(r[0] for r in conn.execute("SELECT version_num FROM alembic_version"))


def _qualified(conn: psycopg.Connection[Any], table: str) -> str:
    return sql.Identifier("public", table).as_string(conn)


def prepare(source: Connect, target: Connect, migrate: Callable[[], None]) -> dict[str, Any]:
    """Migrate the target to head, check both sides agree, empty the target."""
    migrate()
    with source() as src, target() as dst:
        src_version, dst_version = _versions(src), _versions(dst)
        if src_version != dst_version:
            return {
                "status": "error",
                "message": f"alembic_version differs: source {src_version}, target "
                f"{dst_version}; deploy first so both run the same migrations",
            }
        names = [name for name, _ in _tables(dst)]
        dst.execute(
            sql.SQL("TRUNCATE {}").format(
                sql.SQL(", ").join(sql.Identifier("public", n) for n in names)
            )
        )
        tables = [{"table": name, "bytes": size} for name, size in _tables(src)]
    log_event("INFO", "clone_prepared", item_count=len(tables), phase="clone_prepare")
    return {"status": "ok", "revision": src_version, "tables": tables}


def copy_table(source: Connect, target: Connect, table: str) -> dict[str, Any]:
    """Replace one target table with the source's rows, triggers and FK checks off."""
    started = time.monotonic()
    with source() as src, target() as dst:
        if table not in {name for name, _ in _tables(src)}:
            return {"status": "error", "message": f"unknown table: {table}"}
        qualified = _qualified(dst, table)
        dst_cols = dst.execute(_COLUMNS_SQL, (qualified,)).fetchall()
        src_names = {r[0] for r in src.execute(_COLUMNS_SQL, (qualified,))}
        if {r[0] for r in dst_cols} != src_names:
            return {
                "status": "error",
                "message": f"{table}: columns differ between source and target",
            }
        # Generated columns are computed by the target and refuse explicit values.
        cols = sql.SQL(", ").join(sql.Identifier(r[0]) for r in dst_cols if not r[1])
        ident = sql.Identifier("public", table)

        # One transaction (the `with` commits): replica role skips user triggers (e.g. the
        # analysis_pending ones, so flags copy as they are) and FK triggers, so tables load in
        # any order. DELETE, not TRUNCATE: TRUNCATE refuses FK-referenced tables regardless,
        # and prepare already emptied the table, so this only matters on a re-run.
        dst.execute("SET LOCAL session_replication_role = replica")
        dst.execute(sql.SQL("DELETE FROM {}").format(ident))
        cur = dst.cursor()
        with (
            src.cursor().copy(
                sql.SQL("COPY (SELECT {} FROM {}) TO STDOUT").format(cols, ident)
            ) as out,
            cur.copy(
                sql.SQL("COPY {} ({}) FROM STDIN").format(ident, cols),
                writer=_DrainingWriter(cur),
            ) as into,
        ):
            for block in out:
                into.write(block)
        row = dst.execute(sql.SQL("SELECT count(*) FROM {}").format(ident)).fetchone()
        rows = int(row[0]) if row else 0
    seconds = round(time.monotonic() - started, 1)
    log_event(
        "INFO",
        "clone_table_copied",
        table_name=table,
        count=rows,
        duration_ms=int(seconds * 1000),
        phase="clone_table",
    )
    return {"status": "ok", "table": table, "rows": rows, "seconds": seconds}


def finish(source: Connect, target: Connect) -> dict[str, Any]:
    """Carry the sequences over, VACUUM, and compare exact row counts per table."""
    with source() as src, target() as dst:
        dst.autocommit = True  # VACUUM refuses a transaction block
        sequences = src.execute(
            "SELECT sequencename, last_value FROM pg_sequences"
            " WHERE schemaname = 'public' AND last_value IS NOT NULL"
        ).fetchall()
        for name, last_value in sequences:
            dst.execute(_SETVAL_SQL, (_qualified(dst, name), last_value))
        # Autovacuum ran while other COPY transactions were open, so it set no visibility
        # map bits and won't come back (2026-12-12): index-only scans fetched the heap.
        names = [sql.Identifier("public", name) for name, _ in _tables(dst)]
        dst.execute(sql.SQL("VACUUM (FREEZE, ANALYZE) {}").format(sql.SQL(", ").join(names)))
        tables: dict[str, list[int]] = {}
        for name, _ in _tables(src):
            count = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("public", name))
            src_row, dst_row = src.execute(count).fetchone(), dst.execute(count).fetchone()
            tables[name] = [int(src_row[0]) if src_row else 0, int(dst_row[0]) if dst_row else 0]
    mismatches = sorted(name for name, (a, b) in tables.items() if a != b)
    log_event(
        "INFO" if not mismatches else "ERROR",
        "clone_finished",
        item_count=len(tables),
        count=len(mismatches),
        phase="clone_finish",
    )
    return {
        "status": "mismatch" if mismatches else "ok",
        "sequences": len(sequences),
        "tables": tables,
        "mismatches": mismatches,
    }

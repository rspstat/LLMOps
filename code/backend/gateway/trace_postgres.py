"""PostgreSQL trace store, with the same table as SQLite. Needs `uv sync --group postgres`."""

import json
from collections.abc import Sequence

from gateway.trace import COLUMNS, SCHEMA, TraceEvent, event_from_row, event_to_row

_INSTALL_HINT = "a postgresql:// DATABASE_URL needs the driver: `uv sync --group postgres`"


class PostgresTraceStore:
    """Opens a connection per call, so it is safe to use from worker threads.

    That costs a connection set-up per request; a busy deployment would put a pool (or
    PgBouncer) in front.
    """

    def __init__(self, url: str) -> None:
        try:
            import psycopg
        except ImportError as exc:
            raise ImportError(_INSTALL_HINT) from exc
        self._psycopg = psycopg
        self._url = url
        with self._connect() as conn:
            conn.execute(SCHEMA)

    def _connect(self):
        # UTF-8 on the wire whatever the server's default is; prompts may be Korean.
        return self._psycopg.connect(self._url, connect_timeout=10, client_encoding="utf8")

    def write_many(self, events: Sequence[TraceEvent]) -> None:
        placeholders = ", ".join(["%s"] * len(COLUMNS.split(", ")))
        statement = f"INSERT INTO trace_events ({COLUMNS}) VALUES ({placeholders})"
        with self._connect() as conn, conn.cursor() as cursor:  # commits, or rolls back as one
            cursor.executemany(statement, [event_to_row(e) for e in events])

    def get(self, request_id: str) -> list[TraceEvent]:
        statement = f"SELECT {COLUMNS} FROM trace_events WHERE request_id = %s ORDER BY seq"
        with self._connect() as conn:
            rows = conn.execute(statement, (request_id,)).fetchall()
        return [event_from_row(row, json.loads) for row in rows]

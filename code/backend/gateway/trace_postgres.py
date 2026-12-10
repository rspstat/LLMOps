"""PostgreSQL trace store, with the same table as SQLite. Needs `uv sync --group postgres`."""

import json
from collections.abc import Sequence

from gateway.trace import (
    COLUMNS,
    COST_INDEX,
    COST_SINCE,
    FIRST_EVENT_INDEX,
    FIRST_EVENTS_SINCE,
    SCHEMA,
    RequestWindow,
    TraceEvent,
    event_from_row,
    event_to_row,
    group_requests,
    pick_requests,
)

_INSTALL_HINT = "a postgresql:// DATABASE_URL needs the driver: `uv sync --group postgres`"
# Any number of its own: an advisory lock is only a number the gateway's processes agree on.
_SCHEMA_LOCK = 0x4C4C4D4F7073  # the bytes of "LLMOps"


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
            # Several workers can start against an empty database at once, and PostgreSQL's
            # `CREATE ... IF NOT EXISTS` fails when run side by side. Held until the commit.
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
            conn.execute(SCHEMA)
            conn.execute(FIRST_EVENT_INDEX)
            conn.execute(COST_INDEX)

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

    def requests_since(self, client: str, since: str, limit: int) -> RequestWindow:
        rows: list = []
        with self._connect() as conn:
            # A named (server-side) cursor, so that stopping early does not fetch the whole window.
            with conn.cursor(name="first_events") as first_events:
                first_events.execute(FIRST_EVENTS_SINCE.format(mark="%s"), (since,))
                ids, truncated = pick_requests(first_events, client, limit)
            if ids:
                query = f"SELECT {COLUMNS} FROM trace_events WHERE request_id = ANY(%s)"
                rows = conn.execute(query, (ids,)).fetchall()
        return RequestWindow(group_requests(ids, rows), truncated)

    def cost_since(self, since: str) -> float:
        with self._connect() as conn:
            return float(conn.execute(COST_SINCE.format(mark="%s"), (since,)).fetchone()[0])

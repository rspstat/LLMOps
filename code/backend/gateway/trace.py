import asyncio
import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

SQLITE_URL_PREFIX = "sqlite:///"

logger = logging.getLogger("llmops.trace")


def utc_iso(moment: datetime) -> str:
    """The form `created_at` is stored in. Same width every time, so text order is time order."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def _now_iso() -> str:
    return utc_iso(datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One pipeline stage (guard / router / provider) of one request."""

    request_id: str
    seq: int
    stage: str
    decision: str
    confidence: float | None = None
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now_iso)


class TraceRecorder:
    """Collects the ordered events of a single request, to be flushed to a store at the end."""

    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        self.events: list[TraceEvent] = []

    def record(self, stage: str, decision: str, **fields: Any) -> TraceEvent:
        event = TraceEvent(
            request_id=self.request_id,
            seq=len(self.events),
            stage=stage,
            decision=decision,
            **fields,
        )
        self.events.append(event)
        return event


@dataclass(frozen=True, slots=True)
class RequestWindow:
    """Some of one client's requests since a point in time."""

    requests: list[list[TraceEvent]]  # newest first; the events of each ordered by `seq`
    truncated: bool  # there were more than asked for, and the older ones are left out


class TraceStore(Protocol):
    """Persistence for trace events. Implementations must be safe to call from worker threads."""

    def write_many(self, events: Sequence[TraceEvent]) -> None: ...

    def get(self, request_id: str) -> list[TraceEvent]:
        """All events of a request ordered by `seq`; empty list if unknown."""
        ...

    def requests_since(self, client: str, since: str, limit: int) -> RequestWindow:
        """The client's newest `limit` requests whose first event is at `since` or later.

        `since` is in the form of `utc_iso`.
        """
        ...

    def cost_since(self, since: str) -> float:
        """USD spent by every client, from the events recorded at `since` or later."""
        ...


def client_of(event: TraceEvent) -> str | None:
    """The name of the key that made the request, as recorded on its first event."""
    return event.detail.get("api_key")


# Column types are deliberately portable (TEXT / INTEGER / DOUBLE PRECISION, composite primary
# key, no AUTOINCREMENT) so the same DDL moves to PostgreSQL later; JSON and timestamps are TEXT
# for now and become JSONB / TIMESTAMPTZ there.
SCHEMA = """
CREATE TABLE IF NOT EXISTS trace_events (
    request_id        TEXT NOT NULL,
    seq               INTEGER NOT NULL,
    stage             TEXT NOT NULL,
    decision          TEXT NOT NULL,
    confidence        DOUBLE PRECISION,
    model             TEXT,
    prompt_tokens     INTEGER,
    completion_tokens INTEGER,
    cost_usd          DOUBLE PRECISION,
    latency_ms        INTEGER,
    detail_json       TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    PRIMARY KEY (request_id, seq)
)
"""

COLUMNS = (
    "request_id, seq, stage, decision, confidence, model, prompt_tokens, completion_tokens, "
    "cost_usd, latency_ms, detail_json, created_at"
)

# For `requests_since`: one small index entry per request. Same statement on both databases.
FIRST_EVENT_INDEX = (
    "CREATE INDEX IF NOT EXISTS trace_events_first_by_time ON trace_events (created_at) "
    "WHERE seq = 0"
)
# For `cost_since`, which the budget asks before every request: answered from the index alone.
COST_INDEX = (
    "CREATE INDEX IF NOT EXISTS trace_events_cost_by_time ON trace_events (created_at, cost_usd) "
    "WHERE cost_usd > 0"
)
# `{mark}` is the driver's parameter placeholder.
COST_SINCE = (
    "SELECT COALESCE(SUM(cost_usd), 0) FROM trace_events "
    "WHERE created_at >= {mark} AND cost_usd > 0"
)
FIRST_EVENTS_SINCE = (
    f"SELECT {COLUMNS} FROM trace_events WHERE seq = 0 AND created_at >= {{mark}} "
    "ORDER BY created_at DESC, request_id DESC"
)


def event_to_row(e: TraceEvent) -> tuple:
    """Column values in `COLUMNS` order, shared by every store."""
    return (
        e.request_id,
        e.seq,
        e.stage,
        e.decision,
        e.confidence,
        e.model,
        e.prompt_tokens,
        e.completion_tokens,
        e.cost_usd,
        e.latency_ms,
        json.dumps(e.detail, ensure_ascii=False, sort_keys=True),
        e.created_at,
    )


def event_from_row(r: Sequence, loads: Callable[[str], Any] = json.loads) -> TraceEvent:
    return TraceEvent(
        request_id=r[0],
        seq=r[1],
        stage=r[2],
        decision=r[3],
        confidence=r[4],
        model=r[5],
        prompt_tokens=r[6],
        completion_tokens=r[7],
        cost_usd=r[8],
        latency_ms=r[9],
        detail=loads(r[10]),
        created_at=r[11],
    )


def pick_requests(first_events: Iterable[Sequence], client: str, limit: int) -> tuple[list, bool]:
    """From the rows of first events, newest first: the ids of the client's newest `limit`
    requests, and whether it has more than that.

    The owner sits inside the JSON detail, which the two databases query differently, so it is
    compared here. Reading stops as soon as the answer is known.
    """
    ids: list[str] = []
    for row in first_events:
        event = event_from_row(row)
        if client_of(event) != client:
            continue
        if len(ids) == limit:
            return ids, True
        ids.append(event.request_id)
    return ids, False


def group_requests(request_ids: Sequence[str], rows: Iterable[Sequence]) -> list[list[TraceEvent]]:
    """Event rows in any order, as one list per request in the order of `request_ids`."""
    grouped: dict[str, list[TraceEvent]] = {request_id: [] for request_id in request_ids}
    for row in rows:
        event = event_from_row(row)
        grouped[event.request_id].append(event)
    return [sorted(events, key=lambda e: e.seq) for events in grouped.values()]


class SqliteTraceStore:
    """File-backed SQLite store. Opens a short-lived connection per call, so it is thread-safe.

    SQLite lets one connection write at a time and the ones waiting retry in no particular order,
    so under load one could wait out the timeout and its trace be lost. Writes of this process
    therefore queue on a lock of their own; other processes still meet SQLite's timeout.
    """

    # SQLite limits the number of parameters in one statement.
    _IDS_PER_QUERY = 500
    _BUSY_TIMEOUT_S = 10  # how long SQLite itself waits for a lock another connection holds

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._writing = threading.Lock()
        with closing(self._connect()) as conn, conn:
            conn.execute(SCHEMA)
            conn.execute(FIRST_EVENT_INDEX)
            conn.execute(COST_INDEX)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=self._BUSY_TIMEOUT_S)

    def write_many(self, events: Sequence[TraceEvent]) -> None:
        rows = [event_to_row(e) for e in events]
        placeholders = ", ".join("?" * 12)
        # `conn` as a context manager = one transaction, committed before the lock is let go.
        with self._writing, closing(self._connect()) as conn, conn:
            conn.executemany(f"INSERT INTO trace_events ({COLUMNS}) VALUES ({placeholders})", rows)

    def get(self, request_id: str) -> list[TraceEvent]:
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                f"SELECT {COLUMNS} FROM trace_events WHERE request_id = ? ORDER BY seq",
                (request_id,),
            )
            rows = cursor.fetchall()
        return [event_from_row(r) for r in rows]

    def requests_since(self, client: str, since: str, limit: int) -> RequestWindow:
        rows: list = []
        with closing(self._connect()) as conn:
            first_events = conn.execute(FIRST_EVENTS_SINCE.format(mark="?"), (since,))
            ids, truncated = pick_requests(first_events, client, limit)
            first_events.close()
            for start in range(0, len(ids), self._IDS_PER_QUERY):
                chunk = ids[start : start + self._IDS_PER_QUERY]
                marks = ", ".join("?" * len(chunk))
                query = f"SELECT {COLUMNS} FROM trace_events WHERE request_id IN ({marks})"
                rows += conn.execute(query, chunk).fetchall()
        return RequestWindow(group_requests(ids, rows), truncated)

    def cost_since(self, since: str) -> float:
        with closing(self._connect()) as conn:
            return float(conn.execute(COST_SINCE.format(mark="?"), (since,)).fetchone()[0])


async def flush_trace(store: TraceStore, recorder: TraceRecorder) -> bool:
    """Persist a request's events off the event loop. A trace failure must not fail the request.

    False when the events could not be written.
    """
    try:
        # shield: if the client disconnects mid-flush, the write still completes in its thread.
        await asyncio.shield(asyncio.to_thread(store.write_many, recorder.events))
    except Exception:
        logger.exception("failed to write trace for request %s", recorder.request_id)
        return False
    return True


def create_trace_store(database_url: str) -> TraceStore:
    if database_url.startswith(SQLITE_URL_PREFIX):
        path = database_url[len(SQLITE_URL_PREFIX) :]
        if not path or path == ":memory:":
            raise ValueError("SQLite trace store needs a file path, not an in-memory database")
        return SqliteTraceStore(path)
    if database_url.startswith(("postgresql://", "postgres://")):
        from gateway.trace_postgres import PostgresTraceStore  # imports this module

        return PostgresTraceStore(database_url)
    raise ValueError(f"Unsupported DATABASE_URL scheme: {database_url.split(':', 1)[0]!r}")

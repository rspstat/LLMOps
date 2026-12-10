import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from gateway.app import create_app
from gateway.settings import Settings
from gateway.trace import (
    COST_SINCE,
    FIRST_EVENTS_SINCE,
    RequestWindow,
    SqliteTraceStore,
    TraceEvent,
    TraceRecorder,
    create_trace_store,
    utc_iso,
)


@pytest.fixture(scope="session")
def postgres_url(tmp_path_factory):
    """A throw-away server. Skipped without `uv sync --group postgres --group postgres-test`."""
    pgserver = pytest.importorskip("pixeltable_pgserver")
    pytest.importorskip("psycopg")
    server = pgserver.get_server(tmp_path_factory.mktemp("postgres"))
    yield server.get_uri()
    server.cleanup()


def empty_postgres_store(url):
    import psycopg

    store = create_trace_store(url)
    with psycopg.connect(url) as conn:
        conn.execute("TRUNCATE trace_events")
    return store


@pytest.fixture(params=["sqlite", "postgres"])
def store(request, tmp_path):
    if request.param == "sqlite":
        return SqliteTraceStore(tmp_path / "traces.sqlite3")
    return empty_postgres_store(request.getfixturevalue("postgres_url"))


def duplicate_key_errors() -> tuple[type[Exception], ...]:
    try:
        import psycopg
    except ImportError:
        return (sqlite3.IntegrityError,)
    return (sqlite3.IntegrityError, psycopg.errors.UniqueViolation)


def make_event(request_id="req-1", seq=0, **overrides) -> TraceEvent:
    fields = {"stage": "guard", "decision": "allow"} | overrides
    return TraceEvent(request_id=request_id, seq=seq, **fields)


# --- TraceStore contract: the same tests hold for SQLite and PostgreSQL ---------------------


def test_unknown_request_returns_empty_list(store):
    assert store.get("nope") == []


def test_round_trips_all_fields(store):
    event = make_event(
        stage="provider",
        decision="small",
        confidence=0.5,
        model="tiny",
        prompt_tokens=7,
        completion_tokens=3,
        cost_usd=0.000123,
        latency_ms=42,
        detail={"fallback": True, "메모": "한글"},
    )
    store.write_many([event])
    assert store.get("req-1") == [event]


def test_nullable_fields_stay_none(store):
    store.write_many([make_event()])
    [loaded] = store.get("req-1")
    assert loaded.confidence is None and loaded.cost_usd is None and loaded.latency_ms is None
    assert loaded.detail == {}


def test_events_come_back_ordered_by_seq_and_isolated_by_request(store):
    store.write_many(
        [
            make_event(seq=2, stage="provider", decision="x"),
            make_event(seq=0, stage="guard", decision="allow"),
            make_event(seq=1, stage="router", decision="small"),
            make_event(request_id="req-2", seq=0),
        ]
    )
    assert [e.stage for e in store.get("req-1")] == ["guard", "router", "provider"]
    assert len(store.get("req-2")) == 1


def test_write_many_is_atomic(store):
    batch = [make_event(seq=0), make_event(seq=0)]  # duplicate primary key
    with pytest.raises(duplicate_key_errors()):
        store.write_many(batch)
    assert store.get("req-1") == []


def test_concurrent_writers_do_not_lose_events(store):
    def write(i: int) -> None:
        store.write_many([make_event(request_id=f"req-{i}")])

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    assert all(len(store.get(f"req-{i}")) == 1 for i in range(40))


# --- a client's requests over a period -------------------------------------------------------

NOON = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def at(minutes: float) -> str:
    return utc_iso(NOON + timedelta(minutes=minutes))


def write_request(store, request_id: str, client: str | None, minutes: float) -> None:
    detail = {} if client is None else {"api_key": client}
    store.write_many(
        [
            make_event(request_id, 0, detail=detail, created_at=at(minutes)),
            make_event(request_id, 1, stage="router", decision="small", created_at=at(minutes)),
        ]
    )


def ids_of(window) -> list[str]:
    return [events[0].request_id for events in window.requests]


def test_requests_since_returns_the_clients_requests_newest_first(store):
    write_request(store, "old", "alice", 1)
    write_request(store, "bobs", "bob", 2)
    write_request(store, "new", "alice", 3)
    write_request(store, "before-clients-were-recorded", None, 4)
    window = store.requests_since("alice", at(0), limit=10)
    assert ids_of(window) == ["new", "old"]
    assert [[e.stage for e in events] for events in window.requests] == [["guard", "router"]] * 2
    assert window.truncated is False


def test_requests_since_includes_the_boundary_and_leaves_out_earlier_ones(store):
    write_request(store, "before", "alice", -0.001)
    write_request(store, "boundary", "alice", 0)
    write_request(store, "after", "alice", 0.001)
    assert ids_of(store.requests_since("alice", at(0), limit=10)) == ["after", "boundary"]


def test_requests_since_cuts_at_the_limit_and_says_so(store):
    for i in range(5):
        write_request(store, f"a{i}", "alice", i)
        write_request(store, f"b{i}", "bob", i + 0.5)  # others do not use up the limit
    cut = store.requests_since("alice", at(0), limit=3)
    assert ids_of(cut) == ["a4", "a3", "a2"] and cut.truncated is True
    exact = store.requests_since("alice", at(0), limit=5)
    assert len(exact.requests) == 5 and exact.truncated is False


def test_requests_since_with_nothing_to_show(store):
    assert store.requests_since("alice", at(0), limit=10) == RequestWindow([], False)
    write_request(store, "bobs", "bob", 1)
    assert store.requests_since("alice", at(0), limit=10) == RequestWindow([], False)


def test_requests_since_reads_more_requests_than_fit_in_one_query(store):
    events = []
    for i in range(1100):
        detail = {"api_key": "alice"}
        events.append(make_event(f"r{i:04}", 0, detail=detail, created_at=at(i / 100)))
        events.append(make_event(f"r{i:04}", 1, stage="router", created_at=at(i / 100)))
    store.write_many(events)
    window = store.requests_since("alice", at(0), limit=2000)
    assert ids_of(window) == [f"r{i:04}" for i in reversed(range(1100))]
    assert all(len(events) == 2 for events in window.requests)


def test_cost_since_adds_up_every_clients_costs_from_the_boundary_on(store):
    assert store.cost_since(at(0)) == 0.0
    rows = [("a", -1, 100.0), ("b", 0, 1.0), ("c", 1, 2.0), ("d", 2, None), ("e", 3, 0.0)]
    store.write_many(
        [make_event(name, cost_usd=cost, created_at=at(minute)) for name, minute, cost in rows]
    )
    assert store.cost_since(at(0)) == pytest.approx(3.0)
    assert store.cost_since(at(1.5)) == 0.0


def test_threads_of_one_process_do_not_lock_each_other_out_of_sqlite(tmp_path, monkeypatch):
    """Under load a thread could wait out SQLite's own timeout and lose its request's trace."""
    store = SqliteTraceStore(tmp_path / "traces.sqlite3")
    # No waiting inside SQLite, so that only the store's own queue keeps the writers apart.
    monkeypatch.setattr(SqliteTraceStore, "_BUSY_TIMEOUT_S", 0, raising=False)
    writers, each = 16, 20
    barrier = Barrier(writers)

    def write(writer):
        barrier.wait()
        for number in range(each):
            store.write_many([make_event(f"req-{writer}-{number}")])

    with ThreadPoolExecutor(writers) as pool:
        list(pool.map(write, range(writers)))  # raises what a writer raised

    with closing(sqlite3.connect(tmp_path / "traces.sqlite3")) as conn:
        assert conn.execute("SELECT COUNT(*) FROM trace_events").fetchone()[0] == writers * each


def test_stored_times_have_a_fixed_width_even_on_a_whole_second():
    assert utc_iso(NOON) == "2026-11-28T12:00:00.000000+00:00"
    korea = timezone(timedelta(hours=9))
    assert utc_iso(NOON.astimezone(korea)) == utc_iso(NOON)
    assert len(make_event().created_at) == len(utc_iso(NOON))


# --- SQLite specifics ----------------------------------------------------------------------


def test_data_persists_across_store_instances(tmp_path):
    path = tmp_path / "t.sqlite3"
    SqliteTraceStore(path).write_many([make_event()])
    assert len(SqliteTraceStore(path).get("req-1")) == 1


def test_creates_missing_parent_directory(tmp_path):
    SqliteTraceStore(tmp_path / "nested" / "dir" / "t.sqlite3")
    assert (tmp_path / "nested" / "dir" / "t.sqlite3").exists()


def test_a_database_made_before_the_index_gets_it_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.sqlite3"
    SqliteTraceStore(path).write_many([make_event()])
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("DROP INDEX trace_events_first_by_time")
        conn.execute("DROP INDEX trace_events_cost_by_time")
    assert len(SqliteTraceStore(path).get("req-1")) == 1
    with closing(sqlite3.connect(path)) as conn:
        indexes = [row[1] for row in conn.execute("PRAGMA index_list(trace_events)")]
        plans = {
            name: conn.execute("EXPLAIN QUERY PLAN " + query.format(mark="?"), ("2026",)).fetchall()
            for name, query in (
                ("trace_events_first_by_time", FIRST_EVENTS_SINCE),
                ("trace_events_cost_by_time", COST_SINCE),
            )
        }
    for name, plan in plans.items():
        assert name in indexes
        assert any(name in row[3] for row in plan), plan


# --- recorder and factory ------------------------------------------------------------------


def test_recorder_numbers_events_in_order():
    recorder = TraceRecorder("req-9")
    recorder.record("guard", "allow", confidence=0.0)
    recorder.record("router", "small")
    assert [(e.request_id, e.seq, e.stage) for e in recorder.events] == [
        ("req-9", 0, "guard"),
        ("req-9", 1, "router"),
    ]


def test_factory_builds_sqlite_store_from_url(tmp_path):
    path = tmp_path / "f.sqlite3"
    store = create_trace_store(f"sqlite:///{path.as_posix()}")
    store.write_many([make_event()])
    assert path.exists()


def test_factory_rejects_memory_and_unknown_schemes():
    with pytest.raises(ValueError, match="file path"):
        create_trace_store("sqlite:///:memory:")
    with pytest.raises(ValueError, match="mysql"):
        create_trace_store("mysql://localhost/db")


def test_factory_says_how_to_install_a_missing_postgres_driver(monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg", None)
    with pytest.raises(ImportError, match="uv sync --group postgres"):
        create_trace_store("postgresql://u:p@localhost/db")


def test_the_database_password_is_not_shown_by_the_settings():
    settings = Settings(_env_file=None, database_url="postgresql://u:hunter2@db/llmops")
    assert "hunter2" not in repr(settings) and "hunter2" not in str(settings.model_dump())


# --- PostgreSQL specifics ------------------------------------------------------------------


def test_postgres_keeps_korean_and_emoji_and_survives_a_second_start(postgres_url):
    first = empty_postgres_store(postgres_url)
    text = "한글 😀 " + chr(0x2028)
    first.write_many([make_event(detail={"input": text})])
    again = create_trace_store(postgres_url)  # creating the table again changes nothing
    assert again.get("req-1")[0].detail == {"input": text}


def test_the_gateway_runs_on_postgres(postgres_url):
    empty_postgres_store(postgres_url)
    settings = Settings(_env_file=None, gateway_api_key="k", database_url=postgres_url)
    client = TestClient(create_app(settings))
    headers = {"Authorization": "Bearer k"}
    body = {"messages": [{"role": "user", "content": "안녕하세요"}]}
    response = client.post("/v1/chat/completions", json=body, headers=headers)
    assert response.status_code == 200
    trace = client.get(f"/v1/traces/{response.headers['X-Request-ID']}", headers=headers)
    assert [e["stage"] for e in trace.json()["events"]] == [
        "guard",
        "router",
        "provider",
        "output_guard",
    ]


def start_at_once(url: str, starters: int = 8) -> None:
    barrier = Barrier(starters)

    def start(_):
        barrier.wait()
        create_trace_store(url)

    with ThreadPoolExecutor(starters) as pool:
        list(pool.map(start, range(starters)))  # raises what a starter raised


def test_several_workers_can_start_against_an_empty_postgres_at_once(postgres_url):
    """`CREATE TABLE IF NOT EXISTS` run side by side fails in PostgreSQL without a lock."""
    import psycopg

    for _ in range(5):
        with psycopg.connect(postgres_url) as conn:
            conn.execute("DROP TABLE IF EXISTS trace_events")
        start_at_once(postgres_url)


def test_several_workers_can_start_against_a_new_sqlite_file_at_once(tmp_path):
    for attempt in range(5):
        start_at_once(f"sqlite:///{(tmp_path / f'{attempt}.sqlite3').as_posix()}")

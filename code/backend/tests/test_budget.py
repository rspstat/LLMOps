from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from gateway.app import create_app
from gateway.budget import BudgetGuard
from gateway.settings import Settings
from gateway.trace import SqliteTraceStore, TraceEvent, utc_iso
from providers.mock import MockProvider
from providers.registry import ProviderRegistry

URL = "/v1/chat/completions"
ALICE = {"Authorization": "Bearer alice-key"}
BOB = {"Authorization": "Bearer bob-key"}
KOREA = timezone(timedelta(hours=9))
# Saturday 28 November, 09:30 in Korea: still the 28th there, 00:30 in UTC.
NOW = datetime(2026, 11, 28, 9, 30, tzinfo=KOREA)


def spent(store, cost: float, at: datetime, request_id: str) -> None:
    event = TraceEvent(request_id, 0, "provider", "ok", cost_usd=cost, created_at=utc_iso(at))
    store.write_many([event])


@pytest.fixture
def store(tmp_path) -> SqliteTraceStore:
    return SqliteTraceStore(tmp_path / "budget.sqlite3")


def guard(store, *, daily=0.0, monthly=0.0, now=NOW) -> BudgetGuard:
    return BudgetGuard(store, daily_usd=daily, monthly_usd=monthly, clock=lambda: now)


# --- periods and sums -------------------------------------------------------------------------


def test_the_day_and_month_are_those_of_the_servers_clock(store):
    midnight = NOW.replace(hour=0, minute=0)
    spent(store, 1.0, midnight - timedelta(seconds=1), "yesterday")  # 14:59:59 UTC on the 27th
    spent(store, 2.0, midnight, "today")
    spent(store, 4.0, midnight.replace(day=1), "first-of-month")
    spent(store, 8.0, midnight.replace(day=1) - timedelta(seconds=1), "october")
    day, month = guard(store, daily=10, monthly=100).status()
    assert (day.period, day.spent_usd, day.resets_at.isoformat()) == (
        "day",
        2.0,
        "2026-11-29T00:00:00+09:00",
    )
    assert (month.period, month.spent_usd, month.resets_at.isoformat()) == (
        "month",
        7.0,
        "2026-12-01T00:00:00+09:00",
    )


def test_december_rolls_over_into_january(store):
    [month] = guard(store, monthly=1, now=datetime(2026, 12, 31, 23, 59, tzinfo=UTC)).status()
    assert month.resets_at.isoformat() == "2027-01-01T00:00:00+00:00"
    assert month.seconds_left(datetime(2026, 12, 31, 23, 59, tzinfo=UTC)) == 60


def test_only_configured_periods_are_reported(store):
    assert guard(store).enabled is False and guard(store).status() == []
    assert [s.period for s in guard(store, daily=1).status()] == ["day"]
    assert [s.period for s in guard(store, monthly=1).status()] == ["month"]


def test_a_limit_is_reached_at_exactly_the_amount(store):
    budget = guard(store, daily=1.0)
    spent(store, 0.999999, NOW, "a")
    assert budget.exceeded() is None
    spent(store, 0.000001, NOW, "b")
    assert budget.exceeded().period == "day"


def test_when_both_limits_are_reached_the_later_reset_counts(store):
    spent(store, 5.0, NOW, "a")
    assert guard(store, daily=1, monthly=1).exceeded().period == "month"
    assert guard(store, daily=1, monthly=100).exceeded().period == "day"


def test_costs_of_unwritten_traces_still_count(store):
    budget = guard(store, daily=1.0)
    events = [
        TraceEvent("lost", 0, "guard", "allow", created_at=utc_iso(NOW)),
        TraceEvent("lost", 1, "provider", "ok", cost_usd=1.5, created_at=utc_iso(NOW)),
    ]
    budget.add_unrecorded(events)
    assert budget.status()[0].spent_usd == 1.5
    # Next day they no longer count, and an old entry is dropped when a new one arrives.
    budget.clock = lambda: NOW + timedelta(days=40)
    assert budget.status()[0].spent_usd == 0.0
    later = utc_iso(NOW + timedelta(days=40))
    budget.add_unrecorded([TraceEvent("l2", 0, "provider", "ok", cost_usd=0.1, created_at=later)])
    assert len(budget._unrecorded) == 1


def test_without_a_limit_nothing_is_remembered(store):
    budget = guard(store)
    budget.add_unrecorded([TraceEvent("x", 0, "provider", "ok", cost_usd=1.0)])
    assert budget._unrecorded == []


# --- the gateway ------------------------------------------------------------------------------


def make_client(settings: Settings, trace_store, providers=None, **overrides) -> TestClient:
    base = settings.model_dump()
    base.update(
        gateway_api_key="",
        gateway_api_keys={"alice": "alice-key", "bob": "bob-key"},
        small_price_in_per_mtok=1000.0,
        small_price_out_per_mtok=1000.0,
        **overrides,
    )
    app = create_app(Settings(_env_file=None, **base), trace_store=trace_store, providers=providers)
    return TestClient(app)


def ask(client: TestClient, headers=ALICE, **extra):
    body = {"messages": [{"role": "user", "content": "hello"}], **extra}
    return client.post(URL, json=body, headers=headers)


def test_requests_are_refused_once_the_budget_is_spent(settings, store):
    small = MockProvider("small")
    providers = ProviderRegistry(routes={"small": small, "frontier": MockProvider("frontier")})
    client = make_client(settings, store, providers, budget_daily_usd=0.000001)
    assert ask(client).status_code == 200  # nothing spent yet
    cost = store.cost_since("2000")
    assert cost >= 0.000001

    refused = ask(client, BOB)  # the limit is for the whole gateway
    assert refused.status_code == 429
    assert refused.json()["error"] == {
        "message": "Daily budget reached; new requests are refused until it resets",
        "type": "insufficient_quota",
        "param": None,
        "code": "budget_exceeded",
    }
    assert 0 < int(refused.headers["Retry-After"]) <= 24 * 3600
    assert small.calls == 1  # nothing was called for the refused request
    assert store.cost_since("2000") == cost
    assert store.get(refused.headers["X-Request-ID"]) == []


def test_a_streamed_request_is_refused_with_the_same_json(settings, store):
    client = make_client(settings, store, budget_monthly_usd=0.000001)
    ask(client)
    refused = ask(client, stream=True)
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "budget_exceeded"
    assert refused.json()["error"]["message"].startswith("Monthly")


def test_the_key_is_checked_before_the_budget(settings, store):
    client = make_client(settings, store, budget_daily_usd=0.000001)
    ask(client)
    assert ask(client, {"Authorization": "Bearer nope"}).status_code == 401


def test_other_endpoints_keep_working_when_the_budget_is_spent(settings, store):
    client = make_client(settings, store, budget_daily_usd=0.000001)
    first = ask(client)
    assert client.get("/healthz").status_code == 200
    assert client.get("/v1/dashboard", headers=ALICE).status_code == 200
    trace = client.get(f"/v1/traces/{first.headers['X-Request-ID']}", headers=ALICE)
    assert trace.status_code == 200


def test_without_a_budget_the_spending_is_never_asked(settings, store, monkeypatch):
    monkeypatch.setattr(store, "cost_since", lambda since: pytest.fail("asked"))
    client = make_client(settings, store)
    assert ask(client).status_code == 200


def test_not_knowing_what_was_spent_refuses_the_request(settings, store, monkeypatch, caplog):
    def broken(since):
        raise RuntimeError("database is gone")

    small = MockProvider("small")
    providers = ProviderRegistry(routes={"small": small, "frontier": MockProvider("frontier")})
    monkeypatch.setattr(store, "cost_since", broken)
    client = make_client(settings, store, providers, budget_daily_usd=1)
    response = ask(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "budget_unavailable"
    assert "database is gone" not in response.text and small.calls == 0
    assert "could not check the spending budget" in caplog.text


def test_a_failing_trace_write_does_not_make_requests_free(settings, store, monkeypatch):
    def broken(events):
        raise RuntimeError("disk full")

    monkeypatch.setattr(store, "write_many", broken)
    client = make_client(settings, store, budget_daily_usd=0.000001)
    assert ask(client).status_code == 200
    assert ask(client).status_code == 429


def test_the_dashboard_reports_the_gateways_budget(settings, store):
    client = make_client(settings, store, budget_daily_usd=5, budget_monthly_usd=50)
    ask(client, ALICE)
    ask(client, BOB)
    budget = client.get("/v1/dashboard", headers=ALICE).json()["budget"]
    assert [(b["period"], b["limit_usd"]) for b in budget] == [("day", 5.0), ("month", 50.0)]
    # Both keys' spending, although the rest of the dashboard is the caller's own.
    assert budget[0]["spent_usd"] == pytest.approx(store.cost_since("2000"))
    assert datetime.fromisoformat(budget[0]["resets_at"]).utcoffset() is not None


def test_the_dashboard_has_an_empty_budget_when_none_is_set(settings, store):
    client = make_client(settings, store)
    assert client.get("/v1/dashboard", headers=ALICE).json()["budget"] == []


# --- settings ---------------------------------------------------------------------------------

REAL_FRONTIER = {"frontier_provider": "openai", "frontier_model": "m", "openai_api_key": "k"}
PRICED = {"frontier_price_in_per_mtok": 1.0}


def build(**values) -> Settings:
    return Settings(_env_file=None, **values)


@pytest.mark.parametrize(
    ("values", "missing"),
    [
        (REAL_FRONTIER, "FRONTIER_PRICE"),
        ({"small_provider": "slm", "slm_model": "m", "slm_api_key": "k"}, "SMALL_PRICE"),
        (
            {"router_mode": "hybrid", "judge_provider": "jev", "jev_api_key": "k"},
            "JEV_PRICE",
        ),
    ],
)
def test_a_budget_needs_a_price_for_everything_that_bills(values, missing):
    build(**values)  # fine without a budget
    for limit in ("budget_daily_usd", "budget_monthly_usd"):
        with pytest.raises(ValidationError, match=missing):
            build(**values, **{limit: 1.0})


def test_free_and_unused_parts_need_no_price():
    build(budget_daily_usd=1)  # all mock
    build(budget_daily_usd=1, small_provider="slm", slm_model="m")  # self-hosted, no key
    build(budget_daily_usd=1, router_mode="rules", judge_provider="jev", jev_api_key="k")
    build(budget_daily_usd=1, **REAL_FRONTIER, **PRICED)


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf")])
def test_a_budget_must_be_a_plain_amount(value):
    with pytest.raises(ValidationError):
        build(budget_daily_usd=value)


def test_a_blank_budget_line_means_no_limit(monkeypatch):
    monkeypatch.setenv("BUDGET_DAILY_USD", "")
    assert build().budget_daily_usd == 0.0

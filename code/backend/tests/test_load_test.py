from scripts.load_test import MIX, check_traces, inside_gateway_ms


def event(seq, stage, at="2026-12-10T00:00:00.000000+00:00"):
    return (seq, stage, at)


def answered(request_id, kind="plain"):
    return {"request_id": request_id, "kind": kind, "ok": True}


def test_the_mix_is_ten_requests_with_every_kind():
    assert len(MIX) == 10 and set(MIX) == {"plain", "pii", "injection", "stream"}


def test_a_request_with_its_events_has_no_problem():
    stages = {"a": [event(0, "guard"), event(1, "router"), event(2, "provider")]}
    blocked = {"b": [event(0, "guard")]}
    results = [answered("a"), answered("b", "injection"), {"kind": "plain", "ok": False}]
    assert check_traces({**stages, **blocked}, results) == []


def test_missing_stages_and_broken_numbering_are_reported():
    stages = {
        "a": [event(0, "guard"), event(1, "router")],
        "b": [event(0, "guard"), event(1, "router"), event(3, "provider")],
    }
    problems = check_traces(stages, [answered("a"), answered("b"), answered("lost")])
    assert [p.split(":")[0] for p in problems] == ["a", "b", "lost"]


def test_time_inside_the_gateway_is_first_to_last_event():
    stages = {
        "a": [
            event(0, "guard", "2026-12-10T00:00:00.000000+00:00"),
            event(1, "provider", "2026-12-10T00:00:00.250000+00:00"),
        ]
    }
    results = [answered("a"), answered("b", "injection")]
    assert inside_gateway_ms(stages, results) == [250.0]

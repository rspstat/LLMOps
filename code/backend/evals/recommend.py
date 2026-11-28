"""Pick the cheapest promote threshold whose accuracy can be vouched for statistically.

`report` shows the whole cost/accuracy curve. This answers the question an operator actually has:
"I need at least X% accuracy. Which threshold should I run, and can I trust it?"

The rules are fixed here, before any result is looked at:

1. Candidate thresholds are the p(easy) values the judge actually gave to "easy" answers. The
   router sends a request to the small model only when the judge says easy with p(easy) >= tau, so
   its decisions change only at those values and nothing in between needs testing.
2. A candidate is acceptable when the one-sided Wilson lower bound of its accuracy is at least the
   target. A point estimate above the target is not enough: with a small sample the true accuracy
   can be far lower.
3. Among acceptable candidates the cheapest wins; on equal cost the higher (more cautious) one.

Choosing a threshold on the same items that vouch for it is optimistic, so `verify` measures the
chosen threshold again on a separate set; the guarantee is whatever that set says.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from statistics import NormalDist

from evals.cache import CachedItem, CacheMeta
from evals.metrics import ConfigSummary, summarize, wilson_interval, with_baseline
from evals.replay import ConfigSpec, replay, usable_items
from evals.report import drop_stale
from evals.schema import EvalItem
from evals.scorers import Scorer

MAX_REQUIRED_ITEMS = 20_000  # stop searching for a sample size here; beyond it, say so
SMALL_SAMPLE = 100  # below this many items the bounds are wide enough to deserve a warning
SHOWN_CANDIDATES = 12  # rows of the candidate table in the text output


class MockCacheError(ValueError):
    """The cache was collected with an offline mock, so no number in it means anything."""


def z_one_sided(confidence: float) -> float:
    if not 0.5 < confidence < 1:
        raise ValueError("confidence must be between 0.5 and 1 (for example 0.95)")
    return NormalDist().inv_cdf(confidence)


def lower_bound(correct: int, n: int, confidence: float) -> float:
    """One-sided Wilson lower bound of an accuracy; 0.0 when nothing was observed."""
    return wilson_interval(correct, n, z_one_sided(confidence))[0] if n else 0.0


def required_items(accuracy: float, floor: float, confidence: float) -> int | None:
    """How many items it would take for the lower bound to reach `floor`.

    Assumes the observed accuracy stays the same as the sample grows. None when that is impossible
    (accuracy not above the floor) or takes more than MAX_REQUIRED_ITEMS.
    """
    if accuracy <= floor:
        return None
    z = z_one_sided(confidence)
    for n in range(1, MAX_REQUIRED_ITEMS + 1):
        if wilson_interval(round(accuracy * n), n, z)[0] >= floor:
            return n
    return None


@dataclass(frozen=True, slots=True)
class Candidate:
    summary: ConfigSummary
    lower: float | None  # one-sided Wilson lower bound of the accuracy
    acceptable: bool  # lower bound >= the target

    @property
    def name(self) -> str:
        return self.summary.name

    @property
    def tau(self) -> float | None:
        return self.summary.tau


@dataclass(frozen=True, slots=True)
class Verification:
    cache_name: str
    n_scored: int
    n_correct: int
    accuracy: float | None
    lower: float | None
    passed: bool
    warnings: tuple[str, ...] = ()


@dataclass(slots=True)
class Recommendation:
    floor: float
    confidence: float
    policy_version: str | None
    n_items: int  # items that could be replayed
    frontier: Candidate  # always use the frontier model
    small: Candidate  # always use the small model
    candidates: list[Candidate]  # hybrid routing at every candidate threshold
    chosen: Candidate | None
    # Cheapest candidate whose accuracy reaches the target but whose bound does not, and how many
    # items it would take for the bound to get there (None: not at all, or more than the limit).
    promising: Candidate | None = None
    required_items: int | None = None
    verification: Verification | None = None
    warnings: list[str] = field(default_factory=list)


def candidate_taus(items: Sequence[EvalItem], cached: Mapping[str, CachedItem]) -> list[float]:
    """Distinct p(easy) values the judge gave to "easy" answers, ascending."""
    values = set()
    for item in items:
        call = cached[item.id].judge
        if call.error is None and call.choice == "easy":
            values.add(call.probabilities.get("easy", 0.0))
    return sorted(values)


def _check_inputs(floor: float, confidence: float, meta: CacheMeta | None) -> None:
    if not 0 < floor < 1:
        raise ValueError("min accuracy must be a fraction between 0 and 1 (for example 0.95)")
    z_one_sided(confidence)
    _refuse_mock(meta)


def _refuse_mock(meta: CacheMeta | None) -> None:
    if meta is not None and meta.mock_parts():
        raise MockCacheError(
            "this cache was collected with an offline mock ("
            + ", ".join(meta.mock_parts())
            + "), so a recommendation from it would be meaningless"
        )


def _candidate(summary: ConfigSummary, floor: float, confidence: float) -> Candidate:
    if not summary.n_scored:
        return Candidate(summary, None, False)
    lower = lower_bound(summary.n_correct, summary.n_scored, confidence)
    return Candidate(summary, lower, lower >= floor)


def _pick_key(candidate: Candidate) -> tuple[float, float]:
    """Cheapest first; on equal cost the higher threshold (the more cautious one)."""
    return round(candidate.summary.cost_total, 12), -(candidate.tau or 0.0)


def cheapest_acceptable(candidates: Sequence[Candidate], floor: float) -> Candidate | None:
    """Rule 2 and 3: the cheapest candidate whose lower bound reaches `floor`."""
    acceptable = [c for c in candidates if c.lower is not None and c.lower >= floor]
    return min(acceptable, key=_pick_key) if acceptable else None


async def recommend(
    items: Sequence[EvalItem],
    cached: Mapping[str, CachedItem],
    scorer: Scorer,
    *,
    floor: float,
    confidence: float = 0.95,
    meta: CacheMeta | None = None,
) -> Recommendation:
    _check_inputs(floor, confidence, meta)
    fresh, _stale = drop_stale(items, cached, meta)
    usable = usable_items(items, fresh)
    if not usable.items:
        raise ValueError("no usable items in the cache (missing, stale or failed model calls)")

    taus = candidate_taus(usable.items, fresh)
    specs = [ConfigSpec("all_frontier", "all_frontier"), ConfigSpec("all_small", "all_small")]
    specs += [ConfigSpec(f"hybrid@{tau:g}", "hybrid", tau) for tau in taus]
    summaries = with_baseline(
        [summarize(spec, await replay(usable.items, fresh, spec, scorer)) for spec in specs]
    )
    frontier, small, *hybrids = (_candidate(s, floor, confidence) for s in summaries)

    chosen = cheapest_acceptable(hybrids, floor)
    promising, needed = None, None
    if chosen is None:
        # Strictly above the target: an accuracy equal to it can never get its lower bound there.
        reachable = [
            c for c in hybrids if c.summary.accuracy is not None and c.summary.accuracy > floor
        ]
        if reachable:
            promising = min(reachable, key=_pick_key)
            needed = required_items(promising.summary.accuracy, floor, confidence)

    warnings = []
    if len(usable.items) < SMALL_SAMPLE:
        warnings.append(
            f"항목이 {len(usable.items)}개뿐이라 정확도 하한이 넓게 잡힌다. 하한은 표본이 작을수록 "
            "낮아지므로 보수적인 값이다."
        )
    return Recommendation(
        floor=floor,
        confidence=confidence,
        policy_version=meta.policy_version if meta else None,
        n_items=len(usable.items),
        frontier=frontier,
        small=small,
        candidates=hybrids,
        chosen=chosen,
        promising=promising,
        required_items=needed,
        warnings=warnings,
    )


async def verify(
    rec: Recommendation,
    items: Sequence[EvalItem],
    cached: Mapping[str, CachedItem],
    scorer: Scorer,
    *,
    cache_name: str,
    meta: CacheMeta | None = None,
    selection_meta: CacheMeta | None = None,
    notes: Sequence[str] = (),
) -> Verification:
    """Measure the chosen threshold on a set that did not take part in choosing it."""
    if rec.chosen is None or rec.chosen.tau is None:
        raise ValueError("nothing to verify: no threshold was chosen")
    _refuse_mock(meta)
    if meta is not None and selection_meta is not None:
        if meta.policy_version != selection_meta.policy_version:
            raise ValueError(
                f"the verification cache used judge policy {meta.policy_version} but the "
                f"threshold was chosen under {selection_meta.policy_version}; a threshold only "
                "means something for the policy it was measured with"
            )
        if meta.judge != selection_meta.judge:
            raise ValueError(
                f"the verification cache was judged by {meta.judge} but the threshold was chosen "
                f"with {selection_meta.judge}; a threshold only means something for its judge"
            )
    fresh, _stale = drop_stale(items, cached, meta)
    usable = usable_items(items, fresh)
    if not usable.items:
        raise ValueError("no usable items in the verification cache")
    spec = ConfigSpec(f"hybrid@{rec.chosen.tau:g}", "hybrid", rec.chosen.tau)
    summary = summarize(spec, await replay(usable.items, fresh, spec, scorer))
    lower = (
        lower_bound(summary.n_correct, summary.n_scored, rec.confidence)
        if summary.n_scored
        else None
    )
    warnings = list(notes)
    if len(usable.items) < SMALL_SAMPLE:
        warnings.append(f"검증 항목이 {len(usable.items)}개뿐이라 하한이 넓게 잡힌다.")
    return Verification(
        cache_name=cache_name,
        n_scored=summary.n_scored,
        n_correct=summary.n_correct,
        accuracy=summary.accuracy,
        lower=lower,
        passed=lower is not None and lower >= rec.floor,
        warnings=tuple(warnings),
    )


def _pct(x: float | None, digits: int = 1) -> str:
    return "-" if x is None else f"{100 * x:.{digits}f}%"


def _row(label: str, c: Candidate, mark: str = "") -> str:
    s = c.summary
    ok = "합격" if c.acceptable else "-"
    return (
        f"| {label}{mark} | {_pct(s.accuracy)} | {_pct(c.lower)} | "
        f"{_pct(s.cost_saving_vs_frontier)} | {ok} |"
    )


def _shown(rec: Recommendation) -> list[Candidate]:
    if len(rec.candidates) <= SHOWN_CANDIDATES:
        return list(rec.candidates)
    required = [c for c in (rec.chosen, rec.promising) if c is not None]  # rows the text mentions
    ranked = sorted(
        (c for c in rec.candidates if c not in required),
        key=lambda c: (c.lower or 0.0, -c.summary.cost_total),
        reverse=True,
    )
    shown = required + ranked[: SHOWN_CANDIDATES - len(required)]
    return sorted(shown, key=lambda c: c.tau or 0.0)


def render_text(rec: Recommendation) -> str:
    confidence = f"{100 * rec.confidence:g}%"
    policy = rec.policy_version or "알 수 없음"
    lines = [
        f"목표 정확도 {_pct(rec.floor)} 이상 (단측 {confidence} Wilson 하한), "
        f"판정 정책 {policy}, 평가 항목 {rec.n_items}개",
        "",
    ]
    chosen = rec.chosen
    if chosen is not None:
        s = chosen.summary
        lines.append(
            f"선택: `{chosen.name}`  정확도 {_pct(s.accuracy)} (하한 {_pct(chosen.lower)}), "
            f"상용 단독 대비 절감 {_pct(s.cost_saving_vs_frontier)}"
        )
        if rec.verification is not None and not rec.verification.passed:
            # No line to copy: the choice did not hold up on data that did not take part in it.
            lines.append("설정: 권하지 않는다. 검증 데이터에서 목표를 보장하지 못했다.")
        else:
            setting = f"ROUTER_PROMOTE_THRESHOLD={chosen.tau:g}"
            if rec.policy_version == "classifier":  # a local classifier reads no policy text
                setting += "  JUDGE_PROVIDER=classifier"
            elif rec.policy_version:
                setting += f"  ROUTER_POLICY={rec.policy_version}"
            lines.append(f"설정: {setting}")
    else:
        lines.append("선택: 없음. 하한이 목표 이상인 설정이 없어 이 표본으로는 보장할 수 없다.")
        frontier = rec.frontier
        if not frontier.acceptable:
            lines.append(
                f"- 상용 단독조차 정확도 {_pct(frontier.summary.accuracy)}, "
                f"하한 {_pct(frontier.lower)}로 목표에 못 미친다."
            )
        if rec.promising is None:
            lines.append("- 정확도가 목표를 넘는 라우팅 설정이 없어 항목을 늘려도 보장할 수 없다.")
        else:
            p = rec.promising
            lines.append(
                f"- 정확도가 목표를 넘는 가장 싼 후보 `{p.name}`은 정확도 "
                f"{_pct(p.summary.accuracy)}지만 하한이 {_pct(p.lower)}다."
            )
            if rec.required_items is None:
                lines.append(
                    f"  이 정확도가 유지돼도 {MAX_REQUIRED_ITEMS:,}개 항목으로 하한이 "
                    "목표에 닿지 않는다."
                )
            else:
                lines.append(
                    f"  이 정확도가 유지된다면 하한이 목표를 넘으려면 약 {rec.required_items:,}개 "
                    "항목이 필요하다."
                )

    lines += ["", "| 설정 | 정확도 | 하한 | 상용 단독 대비 절감 | 판정 |", "|---|---|---|---|---|"]
    lines.append(_row("상용 단독", rec.frontier))
    lines.append(_row("소형 단독", rec.small))
    for c in _shown(rec):
        lines.append(_row(f"`{c.name}`", c, " ←" if c is chosen else ""))
    if len(rec.candidates) > len(_shown(rec)):
        lines.append(f"(후보 {len(rec.candidates)}개 중 하한이 높은 {SHOWN_CANDIDATES}개만 표시)")

    v = rec.verification
    if v is not None:
        verdict = (
            "통과" if v.passed else "불합격: 선택한 임계값이 검증 데이터에서 목표를 보장하지 못했다"
        )
        lines += [
            "",
            f"검증 (`{v.cache_name}`, {v.n_scored}개): 정확도 {_pct(v.accuracy)} "
            f"(하한 {_pct(v.lower)}) → {verdict}",
        ]
        lines += [f"- 주의: {w}" for w in v.warnings]
    if rec.warnings:
        lines.append("")
        lines += [f"- 주의: {w}" for w in rec.warnings]
    return "\n".join(lines) + "\n"


def _candidate_dict(c: Candidate) -> dict:
    s = c.summary
    return {
        "name": s.name,
        "tau": s.tau,
        "n_scored": s.n_scored,
        "n_correct": s.n_correct,
        "accuracy": s.accuracy,
        "ci_lower": c.lower,
        "acceptable": c.acceptable,
        "cost_per_1k": s.cost_per_1k,
        "cost_saving_vs_frontier": s.cost_saving_vs_frontier,
    }


def to_dict(rec: Recommendation) -> dict:
    v = rec.verification
    return {
        "min_accuracy": rec.floor,
        "confidence": rec.confidence,
        "policy_version": rec.policy_version,
        "n_items": rec.n_items,
        "chosen": _candidate_dict(rec.chosen) if rec.chosen else None,
        "promising": _candidate_dict(rec.promising) if rec.promising else None,
        "required_items": rec.required_items,
        "frontier": _candidate_dict(rec.frontier),
        "small": _candidate_dict(rec.small),
        "candidates": [_candidate_dict(c) for c in rec.candidates],
        "verification": (
            {
                "cache": v.cache_name,
                "n_scored": v.n_scored,
                "n_correct": v.n_correct,
                "accuracy": v.accuracy,
                "ci_lower": v.lower,
                "passed": v.passed,
                "warnings": list(v.warnings),
            }
            if v
            else None
        ),
        "warnings": rec.warnings,
    }

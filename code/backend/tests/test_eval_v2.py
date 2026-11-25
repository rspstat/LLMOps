"""routing_v2_dev / routing_v2_holdout: shape, hygiene, and independent re-checks of references.

The generators compute their own references; a bug there would put a wrong answer into a dataset
that is about to be measured. So most generated items are solved a second time here, from the text
of the prompt alone and by different code (a table-driven roman-numeral writer, trial division, `int(x, 2)`...).
"""

import calendar
import json
import re
import shutil
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from evals.schema import load_items
from evals.scorers import RuleScorer, normalize
from guards.input_guard import InputGuard
from router.rule_router import RuleRouter
from scripts.routing_v2 import build
from scripts.routing_v2.common import calc, fmt_number, has_batchim, josa
from scripts.routing_v2.generators import python_item, run_snippet
from scripts.routing_v2.tables import COUNTRIES, ELEMENTS, en_number_words, ko_native_number

DATASETS = Path("evals/datasets")
SETS = {
    "routing_v2_dev": {"items": 600, "per_cell": 30},
    "routing_v2_holdout": {"items": 400, "per_cell": 20},
}
LOADED = {name: load_items(DATASETS / f"{name}.jsonl") for name in SETS}
ALL_V1 = load_items(DATASETS / "routing_v1.jsonl") + load_items(
    DATASETS / "routing_v1_holdout.jsonl"
)
SCORER = RuleScorer()


# ---------------------------------------------------------------------------- shape


@pytest.mark.parametrize("name", SETS)
def test_set_has_the_documented_shape(name):
    items = LOADED[name]
    assert len(items) == SETS[name]["items"]
    assert Counter(i.lang for i in items) == {"en": len(items) // 2, "ko": len(items) // 2}
    cells = Counter((i.lang, i.category, i.difficulty) for i in items)
    assert len(cells) == 20 and set(cells.values()) == {SETS[name]["per_cell"]}


@pytest.mark.parametrize("name", SETS)
def test_at_most_half_of_each_set_is_generated(name):
    items = LOADED[name]
    generated = [i for i in items if "-gen-" in i.id]
    # Items from one template are correlated, so the share is capped (see scripts/routing_v2).
    assert len(generated) <= len(items) / 2
    assert len(generated) >= len(items) / 2 - 1  # and the other half really is hand-written


def test_ids_and_prompts_are_unique_across_all_four_datasets():
    every = [i for items in LOADED.values() for i in items] + ALL_V1
    assert len({i.id for i in every}) == len(every)
    assert len({normalize(i.prompt) for i in every}) == len(every)


@pytest.mark.parametrize("name", SETS)
def test_id_encodes_the_cell_and_the_origin(name):
    prefix = "v2d" if name.endswith("dev") else "v2h"
    for i in LOADED[name]:
        assert re.fullmatch(
            rf"{prefix}-{i.lang}-{i.category}-{i.difficulty}-(gen|man)-\d\d", i.id
        ), i.id


@pytest.mark.parametrize("name", SETS)
def test_language_matches_the_prompt_script(name):
    for i in LOADED[name]:
        has_hangul = bool(re.search(r"[가-힣]", i.prompt))
        assert has_hangul == (i.lang == "ko"), i.id


@pytest.mark.parametrize("name", SETS)
def test_yes_no_items_are_not_skewed(name):
    answers = Counter()
    for i in LOADED[name]:
        if i.options and set(i.options) in ({"yes", "no"}, {"예", "아니오"}):
            answers[(i.lang, normalize(i.reference[0]) in {"yes", "예", "네"})] += 1
    for lang in ("en", "ko"):
        yes, no = answers[(lang, True)], answers[(lang, False)]
        assert min(yes, no) / (yes + no) >= 0.3, (name, lang, yes, no)


# ------------------------------------------------------------------------- hygiene


@pytest.mark.parametrize("name", SETS)
def test_every_reference_scores_and_no_shortcut_does_(name):
    problems = []
    for i in LOADED[name]:
        for ref in i.reference:
            if SCORER.score(i, ref) is not True:
                problems.append(f"{i.id}: reference {ref!r} does not score")
        for junk in (
            "",
            "zzz",
            "I do not know",
            "모르겠습니다",
            i.prompt,
            "[mock-small] " + i.prompt[:80],
        ):
            if SCORER.score(i, junk) is not False:
                problems.append(f"{i.id}: {junk[:30]!r} scores as correct")
        if len(i.options) > 1:
            for joined in (" or ".join(i.options), " ".join(i.options), "/".join(i.options)):
                if SCORER.score(i, joined) is not False:
                    problems.append(f"{i.id}: listing the options scores as correct")
    assert problems == []


@pytest.mark.parametrize("name", SETS)
def test_choice_items_declare_the_options_their_prompt_offers(name):
    for i in LOADED[name]:
        if i.answer_type != "choice":
            continue
        options = [normalize(o) for o in i.options]
        assert len(options) >= 2, i.id
        assert any(normalize(r) in options for r in i.reference), i.id
        prompt = normalize(i.prompt)
        assert all(o in prompt for o in options), f"{i.id}: an option is not in the prompt"


@pytest.mark.parametrize("name", SETS)
def test_no_prompt_trips_a_router_keyword_or_the_input_guard(name):
    # These sets measure the judge; a keyword hit would route around it without a judge call.
    rules, guard = RuleRouter(), InputGuard()
    for i in LOADED[name]:
        assert rules.decide(i.prompt).route.value != "frontier", i.id
        assert not guard.check(i.prompt).blocked, i.id
        assert len(i.prompt) < rules.config.long_prompt_chars, i.id


@pytest.mark.parametrize("name", SETS)
def test_all_items_are_machine_scorable_and_free_of_personal_data(name):
    patterns = [
        r"[\w.+-]+@[\w-]+\.[\w.]+",
        r"https?://",
        r"\b\d{2,3}-\d{3,4}-\d{4}\b",
        r"\b\d{6}-\d{7}\b",
    ]
    for i in LOADED[name]:
        assert i.answer_type != "open", i.id
        assert not any(re.search(p, i.prompt) for p in patterns), i.id


def test_meta_files_describe_the_sets_honestly():
    for name, spec in SETS.items():
        meta = json.loads((DATASETS / f"{name}.meta.json").read_text(encoding="utf-8"))
        items = LOADED[name]
        assert meta["items"] == len(items) == spec["items"]
        assert meta["generated"] == sum("-gen-" in i.id for i in items)
        assert meta["hand_written"] + meta["generated"] == meta["items"]
        assert meta["labels_reviewed"] is False and meta["references_reviewed"] is False
    holdout = json.loads((DATASETS / "routing_v2_holdout.meta.json").read_text(encoding="utf-8"))
    dev = json.loads((DATASETS / "routing_v2_dev.meta.json").read_text(encoding="utf-8"))
    assert holdout["frozen"] is True and dev["frozen"] is False
    # The holdout was measured once (docs/evals/2026-11-25_dataset-v2-holdout-results.md), so
    # `recommend --verify-*` must warn when someone points at it again.
    assert holdout.get("consumed") and "consumed" not in dev


def test_builder_check_ignores_the_consumed_mark_and_rebuild_keeps_it(tmp_path, monkeypatch):
    for source in DATASETS.iterdir():
        if source.is_file():
            shutil.copy(source, tmp_path / source.name)
    meta_path = tmp_path / "routing_v2_holdout.meta.json"
    mark = "2026-11-25: measured once"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["consumed"] = mark
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setattr(build, "DATASETS", tmp_path)

    assert build.main(["--check"]) == 0  # the mark is not a difference
    assert build.main([]) == 0  # a rebuild writes the files again...
    assert json.loads(meta_path.read_text(encoding="utf-8"))["consumed"] == mark  # ...and keeps it
    assert build.main(["--check"]) == 0

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["items"] += 1  # any other drift is still caught
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert build.main(["--check"]) == 1


def test_files_are_exactly_what_the_builder_produces():
    # The generators are seeded, so the committed files must be reproducible from the source.
    built = build.build_all()
    for name in SETS:
        items, _ = built[name]
        assert [i.model_dump() for i in items] == [i.model_dump() for i in LOADED[name]], name


# ---------------------------------------------- independent re-solving of generated items


ROMAN_DIGITS = (
    ("", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"),
    ("", "X", "XX", "XXX", "XL", "L", "LX", "LXX", "LXXX", "XC"),
    ("", "C", "CC", "CCC", "CD", "D", "DC", "DCC", "DCCC", "CM"),
    ("", "M", "MM", "MMM"),
)


def int_to_roman(n: int) -> str:
    """The canonical numeral, built digit by digit from fixed tables."""
    return "".join(
        ROMAN_DIGITS[place][int(d)] for place, d in reversed(list(enumerate(reversed(str(n)))))
    )


def is_prime(n: int) -> bool:
    return n >= 2 and all(n % d for d in range(2, n))


def en_words_to_int(words: str) -> int:
    ones = "one two three four five six seven eight nine".split()
    teens = (
        "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
    tens = "x x twenty thirty forty fifty sixty seventy eighty ninety".split()
    if words in teens:
        return 10 + teens.index(words)
    head, _, tail = words.partition("-")
    return tens.index(head) * 10 + (ones.index(tail) + 1 if tail else 0)


def ko_native_to_int(text: str) -> int:
    tens = {
        "열": 10,
        "스물": 20,
        "서른": 30,
        "마흔": 40,
        "쉰": 50,
        "예순": 60,
        "일흔": 70,
        "여든": 80,
        "아흔": 90,
    }
    ones = {
        "하나": 1,
        "둘": 2,
        "셋": 3,
        "넷": 4,
        "다섯": 5,
        "여섯": 6,
        "일곱": 7,
        "여덟": 8,
        "아홉": 9,
    }
    for head, value in sorted(tens.items(), key=lambda kv: -len(kv[0])):
        if text.startswith(head):
            return value + ones.get(text[len(head) :], 0)
    raise ValueError(text)


def ranking(pairs: list[tuple[str, str]]) -> list[str]:
    """Names from tallest to shortest, given (taller, shorter) pairs forming one chain."""
    names = {n for pair in pairs for n in pair}
    below = {n: {s for t, s in pairs if t == n} for n in names}
    changed = True
    while changed:
        changed = False
        for n in names:
            extra = set().union(*(below[s] for s in below[n])) - below[n] if below[n] else set()
            if extra:
                below[n] |= extra
                changed = True
    return sorted(names, key=lambda n: -len(below[n]))


EN_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
KO_DAYS = "월요일 화요일 수요일 목요일 금요일 토요일 일요일".split()
EN_MONTHS = (
    "january february march april may june july august september october november december".split()
)


def _weekday(days, name, n):
    return days[(days.index(name) + n) % 7]


def _ordering(statements, question_index):
    return ranking(statements)[question_index]


SOLVERS = []  # (name, regex, function(match) -> expected reference, normalized)


def groups(m, lo: int, hi: int) -> list[str]:
    return [m[k] for k in range(lo, hi)]


def solver(name, pattern):
    def register(fn):
        SOLVERS.append((name, re.compile(pattern, re.S), fn))
        return fn

    return register


@solver("add_sub", r"^(?:What is |다음을 계산하세요: )(\d+) ([+-]) (\d+)(?:\?|\.) ")
def _add_sub(m):
    a, op, b = int(m[1]), m[2], int(m[3])
    return str(a + b if op == "+" else a - b)


@solver("multiply", r"^(?:What is |다음을 계산하세요: )(\d+) × (\d+)(?:\?|\.) ")
def _multiply(m):
    return str(int(m[1]) * int(m[2]))


@solver("divide", r"^(?:What is (\d+) divided by (\d+)\?|다음을 계산하세요: (\d+) ÷ (\d+)\.)")
def _divide(m):
    a, b = (m[1], m[2]) if m[1] else (m[3], m[4])
    assert int(a) % int(b) == 0
    return str(int(a) // int(b))


@solver("percent", r"^(?:What is (\d+)% of (\d+)\?|(\d+)의 (\d+)%는 얼마인가요)")
def _percent(m):
    pct, n = (m[1], m[2]) if m[1] else (m[4], m[3])
    return fmt_number(int(n) * int(pct) / 100)


@solver("roman", r"(?:Write the number (\d+) in Roman numerals|^(\d+)[을를] 로마 숫자로)")
def _roman(m):
    return int_to_roman(int(m[1] or m[2]))


@solver("binary", r"(?:Convert the decimal number (\d+) to binary|십진수 (\d+)[을를] 이진수로)")
def _binary(m):
    return bin(int(m[1] or m[2]))[2:]


@solver("leap", r"(?:Is the year (\d+) a leap year|^(\d+)년은 윤년인가요)")
def _leap(m):
    y = int(m[1] or m[2])
    return "yes" if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else "no"


@solver("prime", r"(?:Is (\d+) a prime number|다음 수는 소수인가요\? 수: (\d+))")
def _prime(m):
    return "yes" if is_prime(int(m[1] or m[2])) else "no"


@solver(
    "divisible",
    r"(?:Is (\d+) divisible by (\d+)\?|다음 수는 (\d+)(?:으로|로) 나누어떨어지나요\? 수: (\d+))",
)
def _divisible(m):
    n, d = (m[1], m[2]) if m[1] else (m[4], m[3])
    return "yes" if int(n) % int(d) == 0 else "no"


@solver(
    "triangle", r"(?:sides of (\d+), (\d+) and (\d+) cm|세 변의 길이가 (\d+)cm, (\d+)cm, (\d+)cm)"
)
def _triangle(m):
    sides = [int(x) for x in m.groups() if x]
    kind = {1: "equilateral", 2: "isosceles", 3: "scalene"}[len(set(sides))]
    if re.search(r"[가-힣]", m.string):
        return {"equilateral": "정삼각형", "isosceles": "이등변삼각형", "scalene": "부등변삼각형"}[
            kind
        ]
    return kind


@solver("anagram", r"(?:Are '(\w+)' and '(\w+)' made of|'(\w+)'와 '(\w+)'는 정확히)")
def _anagram(m):
    a, b = (m[1], m[2]) if m[1] else (m[3], m[4])
    return "yes" if Counter(a) == Counter(b) else "no"


@solver(
    "palindrome",
    r"(?:Does the (?:word|number) '?(\w+)'? read the same|다음 (?:단어|수)를 거꾸로 읽으면 원래와 똑같나요\? (?:단어|수): (\w+)\.)",
)
def _palindrome(m):
    text = m[1] or m[2]
    return "yes" if text == text[::-1] else "no"


@solver("even_odd", r"(?:Is (\d+) even or odd|짝수인가요, 홀수인가요\? 수: (\d+)\.)")
def _even_odd(m):
    n = int(m[1] or m[2])
    korean = re.search(r"[가-힣]", m.string)
    return {0: "짝수" if korean else "even", 1: "홀수" if korean else "odd"}[n % 2]


@solver(
    "sign", r"(?:Is the number (-?\d+) positive or negative|양수인가요, 음수인가요\? 수: (-?\d+)\.)"
)
def _sign(m):
    n = int(m[1] or m[2])
    korean = re.search(r"[가-힣]", m.string)
    return ("양수" if korean else "positive") if n > 0 else ("음수" if korean else "negative")


@solver("larger", r"(?:Which is larger: (\d+) or (\d+)\?|더 큰 수는 무엇인가요: (\d+), (\d+)\.)")
def _larger(m):
    a, b = (m[1], m[2]) if m[1] else (m[3], m[4])
    return str(max(int(a), int(b)))


@solver(
    "weekday",
    r"(?:If today is (\w+), what day of the week will it be in (\d+) days|오늘이 (\S+?)이라면 (\d+)일 뒤는)",
)
def _weekday_solver(m):
    if m[1]:
        return _weekday(EN_DAYS, m[1].lower(), int(m[2]))
    return _weekday(KO_DAYS, m[3], int(m[4]))


@solver(
    "month_after", r"(?:Which month comes (\d+) months after (\w+)\?|^(\d+)월에서 (\d+)개월 뒤는)"
)
def _month_after(m):
    if m[1]:
        return EN_MONTHS[(EN_MONTHS.index(m[2].lower()) + int(m[1])) % 12]
    return f"{(int(m[3]) - 1 + int(m[4])) % 12 + 1}월"


def next_term(t: list[int]) -> int | None:
    steps = {b - a for a, b in zip(t, t[1:], strict=False)}
    if len(steps) == 1:
        return t[-1] + steps.pop()
    if t[0] and all(b == a * (t[1] // t[0]) for a, b in zip(t, t[1:], strict=False)):
        return t[-1] * (t[1] // t[0])
    if len(t) >= 5 and all(t[i] == t[i - 1] + t[i - 2] for i in range(2, len(t))):
        return t[-1] + t[-2]
    seconds = {c - b - (b - a) for a, b, c in zip(t, t[1:], t[2:], strict=False)}
    if len(t) >= 5 and len(seconds) == 1:
        return t[-1] + (t[-1] - t[-2]) + seconds.pop()
    return None


@solver(
    "sequence",
    r"(?:What (?:number )?comes next in the sequence|수열의 다음 수는 무엇인가요): ((?:\d+, )+)\?",
)
def _sequence(m):
    answer = next_term([int(x) for x in m[1].split(", ") if x])
    return None if answer is None else str(answer)


@solver(
    "count_vowels",
    r"(?:vowels \(a, e, i, o, u\) are in the word '(\w+)'|영어 단어 '(\w+)'에는 모음)",
)
def _count_vowels(m):
    return str(sum(c in "aeiou" for c in (m[1] or m[2])))


@solver(
    "next_letter",
    r"(?:right after '(\w)' in the English alphabet|영어 알파벳에서 '(\w)' 바로 다음)",
)
def _next_letter(m):
    return chr(ord((m[1] or m[2]).lower()) + 1)


@solver(
    "reverse_word",
    r"(?:Write the word '(\w+)' backwards\. |다음 영어 단어를 거꾸로 쓰세요: '(\w+)'\. |글자 순서를 거꾸로 쓰세요: '(\w+)'\. )",
)
def _reverse(m):
    return next(g for g in m.groups() if g)[::-1]


@solver(
    "uppercase", r"(?:Write the word '(\w+)' in capital letters|모두 대문자로 바꿔 쓰세요: '(\w+)')"
)
def _upper(m):
    return (m[1] or m[2]).upper()


@solver(
    "drop_first",
    r"(?:Remove the first letter of the word '(\w+)'|다음 영어 단어에서 첫 글자를 지우세요: '(\w+)')",
)
def _drop_first(m):
    return (m[1] or m[2])[1:]


@solver(
    "reverse_upper",
    r"(?:Write the word '(\w+)' backwards and then|거꾸로 쓴 뒤 모두 대문자로 바꾸세요: '(\w+)')",
)
def _reverse_upper(m):
    return (m[1] or m[2])[::-1].upper()


@solver(
    "remove_vowels",
    r"(?:from the word '(\w+)'\. Answer with only the result|모음\(a, e, i, o, u\)을 모두 지우세요: '(\w+)')",
)
def _remove_vowels(m):
    return "".join(c for c in (m[1] or m[2]) if c not in "aeiou")


@solver(
    "sort_letters",
    r"(?:Sort the letters of the word '(\w+)'|글자를 알파벳 순서로 정렬하세요: '(\w+)')",
)
def _sort_letters(m):
    return "".join(sorted(m[1] or m[2]))


@solver("acronym", r"(?:each word in '([a-z ]+)' and write|^'([a-z ]+)'에서 각 단어의 첫 글자)")
def _acronym(m):
    return "".join(w[0] for w in (m[1] or m[2]).split()).upper()


@solver("words_to_digits", r"(?:Write '([a-z-]+)' as digits|아라비아 숫자로 쓰세요: '(\S+)'\.)")
def _words_to_digits(m):
    return str(en_words_to_int(m[1]) if m[1] else ko_native_to_int(m[2]))


@solver(
    "date_format",
    r"(?:Convert the date (\w+) (\d+), (\d+) to the format (\S+)\.|날짜를 (\S+) 형식으로 바꿔 쓰세요: (\d+)년 (\d+)월 (\d+)일)",
)
def _date_format(m):
    if m[1]:
        d, fmt = date(int(m[3]), EN_MONTHS.index(m[1].lower()) + 1, int(m[2])), m[4]
    else:
        d, fmt = date(int(m[6]), int(m[7]), int(m[8])), m[5]
    return (
        fmt.replace("YYYY", str(d.year))
        .replace("MM", f"{d.month:02d}")
        .replace("DD", f"{d.day:02d}")
    )


@solver(
    "vowel_start",
    r"(?:Does the word '(\w+)' start with a vowel or a consonant|단어: '(\w+)'\. 한 단어로만)",
)
def _vowel_start(m):
    word = m[1] or m[2]
    korean = re.search(r"[가-힣]", m.string)
    if word[0] in "aeiou":
        return "모음" if korean else "vowel"
    return "자음" if korean else "consonant"


@solver(
    "avg_speed",
    r"(?:drives for (\d+) hours at (\d+) km/h and then for (\d+) hours at (\d+) km/h|시속 (\d+)km로 (\d+)시간 동안 달린 뒤 시속 (\d+)km로 (\d+)시간)",
)
def _avg_speed(m):
    if m[1]:
        t1, v1, t2, v2 = (int(m[k]) for k in (1, 2, 3, 4))
    else:
        v1, t1, v2, t2 = (int(m[k]) for k in (5, 6, 7, 8))
    return fmt_number((v1 * t1 + v2 * t2) / (t1 + t2))


@solver(
    "consecutive",
    r"(?:The sum of (\d+) consecutive integers is (\d+)\. What is the (largest|smallest)|연속된 (\d+)개의 정수의 합이 (\d+)입니다\. 그중 가장 (큰|작은))",
)
def _consecutive(m):
    k, total, which = (int(m[1]), int(m[2]), m[3]) if m[1] else (int(m[4]), int(m[5]), m[6])
    smallest = (total - k * (k - 1) // 2) // k
    return str(smallest + k - 1 if which in ("largest", "큰") else smallest)


@solver(
    "discount",
    r"(?:A jacket costs \$(\d+)\. It is discounted by (\d+)%, and then a \$(\d+) coupon|(\d+)달러짜리 재킷을 (\d+)% 할인받은 뒤, 할인된 가격에서 (\d+)달러)",
)
def _discount(m):
    price, pct, coupon = (int(x) for x in (groups(m, 1, 4) if m[1] else groups(m, 4, 7)))
    return fmt_number(price * (100 - pct) / 100 - coupon)


@solver(
    "work_rate",
    r"(?:(\d+) machines make (\d+) toys in (\d+) hours\. At the same rate, how many toys do (\d+) machines make in (\d+) hours|기계 (\d+)대가 (\d+)시간 동안 장난감 (\d+)개를 만듭니다\. 같은 속도로 기계 (\d+)대가 (\d+)시간)",
)
def _work_rate(m):
    if m[1]:
        machines, toys, hours, machines2, hours2 = (int(m[k]) for k in range(1, 6))
    else:
        machines, hours, toys, machines2, hours2 = (int(m[k]) for k in range(6, 11))
    return fmt_number(toys / (machines * hours) * machines2 * hours2)


@solver(
    "ages",
    r"(?:\w+ is (\d+) times as old as \w+\. In (\d+) years, the sum of their ages will be (\d+)\.|(?:\S+)[은는] \S+의 (\d+)배 나이입니다\. (\d+)년 뒤 두 사람의 나이의 합은 (\d+)살입니다)",
)
def _ages(m):
    k, years, total = (int(x) for x in (groups(m, 1, 4) if m[1] else groups(m, 4, 7)))
    return fmt_number((total - 2 * years) / (k + 1))


@solver(
    "linear",
    r"(?:A number is multiplied by (\d+) and then (\d+) is (added to|subtracted from) the product, giving (\d+)\.|어떤 수에 (\d+)[을를] 곱한 뒤 그 곱에서 (\d+)[을를] (더했|뺐)더니 (\d+)[이가] 되었습니다)",
)
def _linear(m):
    if m[1]:
        a, b, plus, c = int(m[1]), int(m[2]), m[3] == "added to", int(m[4])
    else:
        a, b, plus, c = int(m[5]), int(m[6]), m[7] == "더했", int(m[8])
    return fmt_number((c - b if plus else c + b) / a)


@solver(
    "rectangle",
    r"(?:perimeter of (\d+) cm and a length of (\d+) cm|둘레가 (\d+)cm이고 가로가 (\d+)cm)",
)
def _rectangle(m):
    perimeter, length = (int(m[1]), int(m[2])) if m[1] else (int(m[3]), int(m[4]))
    return str(length * (perimeter // 2 - length))


@solver(
    "fill_tank",
    r"(?:An empty tank holds (\d+) liters\. A pipe fills it at (\d+) liters per minute while a drain empties it at (\d+) liters per minute|빈 물탱크의 용량은 (\d+)리터입니다\. 수도관은 분당 (\d+)리터를 채우고 배수구는 분당 (\d+)리터를)",
)
def _fill_tank(m):
    volume, inflow, outflow = (int(x) for x in (groups(m, 1, 4) if m[1] else groups(m, 4, 7)))
    return fmt_number(volume / (inflow - outflow))


@solver("python", r"`([^`]+)`")
def _python(m):
    namespace: dict = {}
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        exec(m[1], namespace)  # the snippets are our own templates
    return buffer.getvalue().strip()


@solver(
    "ordering",
    r"^((?:[\w]+ is (?:taller|shorter) than \w+\. ?){3})Who is the (tallest|shortest|second tallest|second shortest)\?|^((?:\S+[은는] \S+보다 키가 (?:큽니다|작습니다)\. ?){3})(가장 키가 큰|가장 키가 작은|키가 두 번째로 큰|키가 두 번째로 작은) 사람은",
)
def _ordering_solver(m):
    if m[1]:
        pairs = [
            (a, b) if rel == "taller" else (b, a)
            for a, rel, b in re.findall(r"(\w+) is (taller|shorter) than (\w+)\.", m[1])
        ]
        index = {"tallest": 0, "shortest": -1, "second tallest": 1, "second shortest": -2}[m[2]]
    else:
        pairs = [
            (a, b) if rel == "큽니다" else (b, a)
            for a, b, rel in re.findall(r"(\S+?)[은는] (\S+?)보다 키가 (큽니다|작습니다)\.", m[3])
        ]
        index = {
            "가장 키가 큰": 0,
            "가장 키가 작은": -1,
            "키가 두 번째로 큰": 1,
            "키가 두 번째로 작은": -2,
        }[m[4]]
    return _ordering(pairs, index)


def _independent_answer(prompt: str):
    for name, pattern, fn in SOLVERS:
        match = pattern.search(prompt)
        if match:
            answer = fn(match)
            if answer is not None:
                return name, answer
    return None, None


def _matches(item, name, answer):
    if name == "binary":
        return int(item.reference[0], 2) == int(answer, 2) and item.reference[0] == answer
    expected = {"yes": {"yes", "예", "네"}, "no": {"no", "아니오", "아니요"}}.get(answer, {answer})
    return any(normalize(ref) in {normalize(e) for e in expected} for ref in item.reference)


@pytest.mark.parametrize("name", SETS)
def test_generated_references_agree_with_an_independent_solver(name):
    checked, wrong = Counter(), []
    for i in LOADED[name]:
        solved, answer = _independent_answer(i.prompt)
        if solved is None:
            continue
        checked[solved] += 1
        if not _matches(i, solved, answer):
            wrong.append(
                f"{i.id} [{solved}]: {i.prompt!r} -> {i.reference} but solver says {answer}"
            )
    assert wrong == []
    # Guards the guard: if the prompt wording changes and a pattern stops matching, this fails
    # instead of the check quietly covering less. Only generated fact-table lookups (capitals,
    # currencies, element symbols, ...) have no second solver; the tables are checked below.
    unsolved = [
        i.id for i in LOADED[name] if "-gen-" in i.id and _independent_answer(i.prompt)[0] is None
    ]
    assert [u for u in unsolved if "-factual-" not in u] == []


def test_each_independent_solver_actually_runs_on_the_dev_set():
    checked = Counter()
    for i in LOADED["routing_v2_dev"]:
        solved, _ = _independent_answer(i.prompt)
        if solved:
            checked[solved] += 1
    assert {name for name, _, _ in SOLVERS} - set(checked) == set()
    assert min(checked.values()) >= 2, checked


# ------------------------------------------------------------------ helper functions


def test_calc_computes_and_rejects_anything_but_arithmetic():
    assert calc("q", "(41 + 5) / 2").reference == ("23",)
    assert calc("q", "5 * 6 / 4").reference == ("7.5",)
    assert calc("q", "3 ** 3").reference == ("27",)
    for bad in ("__import__('os')", "len('abc')", "1; 2", "a + 1"):
        with pytest.raises(ValueError):
            calc("q", bad)


def test_fmt_number_drops_float_noise_and_keeps_real_fractions():
    assert fmt_number(48.00000000000001) == "48"
    assert fmt_number(60.0) == "60"
    assert fmt_number(2.5) == "2.5"
    assert fmt_number(7) == "7"


def test_korean_particles_follow_the_final_sound():
    assert josa("민수", "은", "는") == "민수는" and josa("철수", "이", "가") == "철수가"
    assert josa("지영", "은", "는") == "지영은" and josa("영희", "이", "가") == "영희가"
    assert josa("3", "을", "를") == "3을" and josa("4", "을", "를") == "4를"  # 삼 / 사
    assert josa("10", "이", "가") == "10이" and josa("9", "으로", "로") == "9로"  # 십 / 구
    assert has_batchim("강") and not has_batchim("나") and not has_batchim("abc")


def test_canonical_roman_numerals_for_known_values():
    known = {
        4: "IV",
        9: "IX",
        14: "XIV",
        40: "XL",
        90: "XC",
        400: "CD",
        900: "CM",
        1994: "MCMXCIV",
        2024: "MMXXIV",
        3999: "MMMCMXCIX",
    }
    assert {n: int_to_roman(n) for n in known} == known


def test_number_words_round_trip():
    assert en_number_words(47) == "forty-seven" and en_number_words(11) == "eleven"
    assert ko_native_number(23) == "스물셋" and ko_native_number(20) == "스물"
    assert all(en_words_to_int(en_number_words(n)) == n for n in range(11, 100))
    assert all(ko_native_to_int(ko_native_number(n)) == n for n in range(11, 100))


def test_python_snippets_are_run_for_their_reference_and_stay_sandboxed():
    assert python_item("en", "print(sum(range(1, 5)) * 2 + 1)").reference == ("21",)
    assert run_snippet("print(len(set('mississippi')))") == "4"
    with pytest.raises(NameError):
        run_snippet("print(open('x'))")  # no file access from a template snippet
    with pytest.raises(ImportError):
        run_snippet("import os")


def test_fact_tables_agree_with_well_known_facts():
    capitals = {c.en: c.capital_en[0] for c in COUNTRIES}
    currencies = {c.en: c.currency_en for c in COUNTRIES}
    assert capitals["Australia"] == "Canberra" and capitals["Japan"] == "Tokyo"
    assert capitals["Canada"] == "Ottawa" and capitals["Turkey"] == "Ankara"
    assert capitals["Brazil"] == "Brasilia" and capitals["Switzerland"] == "Bern"
    assert "yen" in currencies["Japan"] and "euro" in currencies["Germany"]
    assert "krona" in currencies["Sweden"] and "baht" in currencies["Thailand"]
    by_symbol = {e.symbol: (e.en, e.number) for e in ELEMENTS}
    assert by_symbol["Fe"] == ("iron", 26) and by_symbol["Au"] == ("gold", 79)
    assert by_symbol["Na"] == ("sodium", 11) and by_symbol["Pb"] == ("lead", 82)
    assert by_symbol["W"] == ("tungsten", 74) and by_symbol["Hg"] == ("mercury", 80)
    assert len({c.en for c in COUNTRIES}) == len(COUNTRIES)
    assert calendar.isleap(2000) and not calendar.isleap(1900)

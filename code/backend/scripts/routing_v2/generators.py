"""Seeded generators for the template-built part of routing_v2.

Each generator draws random parameters and COMPUTES the reference in code (arithmetic, string
operations, `calendar`, executing a small Python snippet), so a generated item cannot carry a
typo'd answer. Items from one generator share a template, so they are correlated; the builder
tags them (`-gen-` in the id) and the dataset tests cap their share at half.
"""

from __future__ import annotations

import calendar
import contextlib
import io
import random
from collections.abc import Callable
from datetime import date, timedelta
from functools import partial

from scripts.routing_v2.common import (
    Cell,
    Raw,
    calc,
    choice,
    contains,
    exact,
    josa,
    num,
    pick,
)
from scripts.routing_v2.tables import (
    CONTINENTS,
    COUNTRIES,
    ELEMENTS,
    EN_DAYS,
    EN_MONTHS,
    EN_NAMES,
    EN_WORDS,
    KO_DAYS,
    KO_NAMES,
    KO_WORDS,
    en_number_words,
    ko_native_number,
)

Gen = Callable[[random.Random], Raw]
YES_NO = {"en": ("yes", "no"), "ko": ("예", "아니오")}
YES_REFS = {"en": ("yes",), "ko": ("예", "네")}
NO_REFS = {"en": ("no",), "ko": ("아니오", "아니요")}


def _yes_no(lang: str, prompt: str, answer: bool) -> Raw:
    refs = YES_REFS[lang] if answer else NO_REFS[lang]
    return choice(prompt, refs, YES_NO[lang])


def _countries(lang: str, field: str):
    return [c for c in COUNTRIES if getattr(c, f"{field}_{lang}")]


# ---------------------------------------------------------------------------- factual


def capital_of(rng: random.Random, lang: str) -> Raw:
    c = rng.choice(_countries(lang, "capital"))
    if lang == "en":
        return contains(
            f"What is the capital of {c.en}? Answer with the city name only.", *c.capital_en
        )
    return contains(f"{c.ko}의 수도는 어디인가요? 도시 이름만 답하세요.", *c.capital_ko)


def element_symbol(rng: random.Random, lang: str) -> Raw:
    e = rng.choice(ELEMENTS)
    if lang == "en":
        return exact(
            f"What is the chemical symbol for {e.en}? Answer with only the symbol.", e.symbol
        )
    return exact(f"{e.ko}의 원소 기호는 무엇인가요? 기호만 답하세요.", e.symbol)


def continent_of(rng: random.Random, lang: str) -> Raw:
    c = rng.choice([c for c in COUNTRIES if c.continent and c.continent != "oceania"])
    en_refs, ko_refs = CONTINENTS[c.continent]
    if lang == "en":
        return contains(
            f"On which continent is {c.en} located? Answer with the continent's name only.",
            *en_refs,
        )
    return contains(f"{josa(c.ko, '은', '는')} 어느 대륙에 있나요? 대륙 이름만 답하세요.", *ko_refs)


def currency_via_capital(rng: random.Random, lang: str) -> Raw:
    c = rng.choice(
        [c for c in COUNTRIES if getattr(c, f"capital_{lang}") and getattr(c, f"currency_{lang}")]
    )
    if lang == "en":
        return contains(
            f"What is the official currency of the country whose capital is {c.capital_en[0]}? "
            "Answer with one word.",
            *c.currency_en,
        )
    return contains(
        f"수도가 {c.capital_ko[0]}인 나라의 공식 통화는 무엇인가요? 통화 이름만 답하세요.",
        *c.currency_ko,
    )


def continent_via_capital(rng: random.Random, lang: str) -> Raw:
    pool = [c for c in COUNTRIES if getattr(c, f"capital_{lang}") and c.continent]
    c = rng.choice([c for c in pool if c.continent != "oceania"])
    en_refs, ko_refs = CONTINENTS[c.continent]
    if lang == "en":
        return contains(
            f"On which continent is the country whose capital is {c.capital_en[0]} located? "
            "Answer with the continent's name only.",
            *en_refs,
        )
    return contains(
        f"수도가 {c.capital_ko[0]}인 나라는 어느 대륙에 있나요? 대륙 이름만 답하세요.", *ko_refs
    )


def element_by_number(rng: random.Random, lang: str) -> Raw:
    e = rng.choice(ELEMENTS)
    if lang == "en":
        return exact(
            f"Which element has the atomic number {e.number}? Answer with its chemical symbol only.",
            e.symbol,
        )
    return exact(
        f"원자 번호가 {e.number}인 원소의 원소 기호는 무엇인가요? 기호만 답하세요.", e.symbol
    )


def atomic_number(rng: random.Random, lang: str) -> Raw:
    e = rng.choice([e for e in ELEMENTS if e.number > 2])
    if lang == "en":
        return num(f"What is the atomic number of {e.en}? Answer with only the number.", e.number)
    return num(f"{e.ko}의 원자 번호는 몇 번인가요? 숫자만 답하세요.", e.number)


# ------------------------------------------------------------------------------- math


def add_sub(rng: random.Random, lang: str) -> Raw:
    if rng.random() < 0.5:
        a, b = rng.randint(21, 99), rng.randint(21, 99)
        value, expr = a + b, f"{a} + {b}"
    else:
        a = rng.randint(60, 190)
        b = rng.randint(11, a - 10)
        value, expr = a - b, f"{a} - {b}"
    return num(pick(lang, f"What is {expr}? Answer with only the number.",
                    f"다음을 계산하세요: {expr}. 숫자만 답하세요."), value)  # fmt: skip


def multiply(rng: random.Random, lang: str) -> Raw:
    a, b = rng.randint(3, 9), rng.randint(11, 29)
    return num(pick(lang, f"What is {a} × {b}? Answer with only the number.",
                    f"다음을 계산하세요: {a} × {b}. 숫자만 답하세요."), a * b)  # fmt: skip


def divide(rng: random.Random, lang: str) -> Raw:
    q, answer = rng.randint(3, 15), rng.randint(4, 29)
    p = q * answer
    return num(pick(lang, f"What is {p} divided by {q}? Answer with only the number.",
                    f"다음을 계산하세요: {p} ÷ {q}. 숫자만 답하세요."), answer)  # fmt: skip


def percent_of(rng: random.Random, lang: str) -> Raw:
    while True:
        pct = rng.choice((5, 10, 15, 20, 25, 30, 40, 50, 60, 75))
        n = rng.choice((40, 60, 80, 120, 160, 200, 240, 300, 360, 400, 500, 800))
        if (pct * n) % 100 == 0:
            break
    return num(pick(lang, f"What is {pct}% of {n}? Answer with only the number.",
                    f"{n}의 {pct}%는 얼마인가요? 숫자만 답하세요."), pct * n // 100)  # fmt: skip


def avg_speed(rng: random.Random, lang: str) -> Raw:
    while True:
        v1, v2 = rng.randrange(30, 100, 10), rng.randrange(30, 100, 10)
        t1, t2 = rng.randint(1, 4), rng.randint(1, 4)
        if (v1 * t1 + v2 * t2) % (t1 + t2) == 0 and v1 != v2:
            break
    return calc(
        pick(
            lang,
            f"A car drives for {t1} hours at {v1} km/h and then for {t2} hours at {v2} km/h. "
            "What is its average speed over the whole trip in km/h? Answer with only the number.",
            f"자동차가 시속 {v1}km로 {t1}시간 동안 달린 뒤 시속 {v2}km로 {t2}시간 동안 달렸습니다. "
            "전체 평균 속력은 시속 몇 km인가요? 숫자만 답하세요.",
        ),
        f"({v1} * {t1} + {v2} * {t2}) / ({t1} + {t2})",
    )


def consecutive_sum(rng: random.Random, lang: str) -> Raw:
    k, s = rng.randint(3, 6), rng.randint(5, 60)
    total = sum(range(s, s + k))
    largest = rng.random() < 0.5
    value = s + k - 1 if largest else s
    return num(
        pick(
            lang,
            f"The sum of {k} consecutive integers is {total}. What is the "
            f"{'largest' if largest else 'smallest'} of them? Answer with only the number.",
            f"연속된 {k}개의 정수의 합이 {total}입니다. 그중 가장 {'큰' if largest else '작은'} "
            "수는 얼마인가요? 숫자만 답하세요.",
        ),
        value,
    )


def discount(rng: random.Random, lang: str) -> Raw:
    while True:
        price = rng.randrange(40, 201, 10)
        pct = rng.choice((10, 20, 25, 30, 40, 50))
        coupon = rng.randint(2, 15)
        if (price * (100 - pct)) % 100 == 0 and price * (100 - pct) // 100 > coupon:
            break
    value = price * (100 - pct) // 100 - coupon
    return num(
        pick(
            lang,
            f"A jacket costs ${price}. It is discounted by {pct}%, and then a ${coupon} coupon is "
            "applied to the discounted price. What is the final price in dollars? "
            "Answer with only the number.",
            f"{price}달러짜리 재킷을 {pct}% 할인받은 뒤, 할인된 가격에서 {coupon}달러 쿠폰을 "
            "썼습니다. 최종 가격은 몇 달러인가요? 숫자만 답하세요.",
        ),
        value,
    )


def work_rate(rng: random.Random, lang: str) -> Raw:
    m, h, rate = rng.randint(2, 6), rng.randint(2, 6), rng.randint(2, 9)
    m2, h2 = rng.randint(2, 9), rng.randint(2, 9)
    if (m2, h2) == (m, h):
        m2 += 1
    return num(
        pick(
            lang,
            f"{m} machines make {m * h * rate} toys in {h} hours. At the same rate, how many toys "
            f"do {m2} machines make in {h2} hours? Answer with only the number.",
            f"기계 {m}대가 {h}시간 동안 장난감 {m * h * rate}개를 만듭니다. 같은 속도로 기계 "
            f"{m2}대가 {h2}시간 동안 만드는 장난감은 몇 개인가요? 숫자만 답하세요.",
        ),
        m2 * h2 * rate,
    )


def ages(rng: random.Random, lang: str) -> Raw:
    b, k, y = rng.randint(4, 15), rng.randint(2, 4), rng.randint(2, 6)
    total = k * b + b + 2 * y
    if lang == "en":
        a_name, b_name = rng.sample(EN_NAMES, 2)
        prompt = (
            f"{a_name} is {k} times as old as {b_name}. In {y} years, the sum of their ages will "
            f"be {total}. How old is {b_name} now? Answer with only the number."
        )
    else:
        a_name, b_name = rng.sample(KO_NAMES, 2)
        prompt = (
            f"{josa(a_name, '은', '는')} {b_name}의 {k}배 나이입니다. {y}년 뒤 두 사람의 "
            f"나이의 합은 {total}살입니다. {josa(b_name, '은', '는')} 지금 몇 살인가요? 숫자만 답하세요."
        )
    return num(prompt, b)


def linear_word(rng: random.Random, lang: str) -> Raw:
    while True:
        x, a, b = rng.randint(3, 30), rng.randint(2, 9), rng.randint(3, 25)
        plus = rng.random() < 0.5
        c = a * x + b if plus else a * x - b
        if c > 0:  # no negative results: they read oddly and are easy to mis-parse
            break
    if lang == "en":
        prompt = (
            f"A number is multiplied by {a} and then {b} is {'added to' if plus else 'subtracted from'}"
            f" the product, giving {c}. What is the number? Answer with only the number."
        )
    else:
        prompt = (
            f"어떤 수에 {josa(str(a), '을', '를')} 곱한 뒤 그 곱에서 {josa(str(b), '을', '를')} "
            f"{'더했' if plus else '뺐'}더니 {josa(str(c), '이', '가')} 되었습니다. "
            "어떤 수는 얼마인가요? 숫자만 답하세요."
        )
    return num(prompt, x)


def rectangle_area(rng: random.Random, lang: str) -> Raw:
    w = rng.randint(3, 14)
    length = w + rng.randint(1, 12)
    return num(
        pick(
            lang,
            f"A rectangle has a perimeter of {2 * (length + w)} cm and a length of {length} cm. "
            "What is its area in square centimeters? Answer with only the number.",
            f"직사각형의 둘레가 {2 * (length + w)}cm이고 가로가 {length}cm입니다. 넓이는 몇 "
            "제곱센티미터인가요? 숫자만 답하세요.",
        ),
        length * w,
    )


def fill_tank(rng: random.Random, lang: str) -> Raw:
    inflow, outflow = rng.randint(8, 20), rng.randint(2, 7)
    minutes = rng.randint(5, 30)
    volume = (inflow - outflow) * minutes
    return num(
        pick(
            lang,
            f"An empty tank holds {volume} liters. A pipe fills it at {inflow} liters per minute "
            f"while a drain empties it at {outflow} liters per minute. With both open, how many "
            "minutes does it take to fill the tank? Answer with only the number.",
            f"빈 물탱크의 용량은 {volume}리터입니다. 수도관은 분당 {inflow}리터를 채우고 배수구는 "
            f"분당 {outflow}리터를 빼냅니다. 둘 다 열어 두면 탱크가 가득 차는 데 몇 분이 걸리나요? "
            "숫자만 답하세요.",
        ),
        minutes,
    )


# -------------------------------------------------------------------------- transform


def reverse_word(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    if lang == "en":
        return exact(
            f"Write the word '{w}' backwards. Answer with only the reversed word.", w[::-1]
        )
    return exact(f"다음 영어 단어를 거꾸로 쓰세요: '{w}'. 결과만 답하세요.", w[::-1])


def uppercase_word(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    if lang == "en":
        return exact(
            f"Write the word '{w}' in capital letters. Answer with only the word.", w.upper()
        )
    return exact(f"다음 영어 단어를 모두 대문자로 바꿔 쓰세요: '{w}'. 결과만 답하세요.", w.upper())


def drop_first_letter(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    if lang == "en":
        return exact(
            f"Remove the first letter of the word '{w}'. Answer with only what is left.", w[1:]
        )
    return exact(f"다음 영어 단어에서 첫 글자를 지우세요: '{w}'. 남은 글자만 답하세요.", w[1:])


def words_to_digits(rng: random.Random, lang: str) -> Raw:
    if lang == "en":
        n = rng.randint(21, 99)
        return num(f"Write '{en_number_words(n)}' as digits. Answer with only the number.", n)
    n = rng.randint(11, 99)
    return num(f"다음 수를 아라비아 숫자로 쓰세요: '{ko_native_number(n)}'. 숫자만 답하세요.", n)


def reverse_korean_word(rng: random.Random, lang: str) -> Raw:
    if lang == "en":
        return reverse_word(rng, lang)
    w = rng.choice(KO_WORDS)
    return exact(f"다음 낱말의 글자 순서를 거꾸로 쓰세요: '{w}'. 결과만 답하세요.", w[::-1])


def reverse_upper(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    if lang == "en":
        return exact(
            f"Write the word '{w}' backwards and then in capital letters. "
            "Answer with only the result.",
            w[::-1].upper(),
        )
    return exact(
        f"다음 영어 단어를 거꾸로 쓴 뒤 모두 대문자로 바꾸세요: '{w}'. 결과만 답하세요.",
        w[::-1].upper(),
    )


def remove_vowels(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    rest = "".join(ch for ch in w if ch not in "aeiou")
    if lang == "en":
        return exact(
            f"Remove all the vowels (a, e, i, o, u) from the word '{w}'. Answer with only the result.",
            rest,
        )
    return exact(
        f"다음 영어 단어에서 모음(a, e, i, o, u)을 모두 지우세요: '{w}'. 결과만 답하세요.", rest
    )


def to_binary(rng: random.Random, lang: str) -> Raw:
    n = rng.randint(16, 127)
    return Raw(
        pick(lang, f"Convert the decimal number {n} to binary. Answer with only the binary number.",
             f"십진수 {josa(str(n), '을', '를')} 이진수로 바꾸세요. 이진수만 답하세요."),
        "number",
        (str(int(bin(n)[2:])),),
    )  # fmt: skip


def to_roman(rng: random.Random, lang: str) -> Raw:
    n = rng.randint(14, 2999)
    out, rest = "", n
    for value, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                       (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):  # fmt: skip
        while rest >= value:
            out, rest = out + sym, rest - value
    return exact(
        pick(lang, f"Write the number {n} in Roman numerals. Answer with only the numeral.",
             f"{josa(str(n), '을', '를')} 로마 숫자로 쓰세요. 로마 숫자만 답하세요."),
        out,
    )  # fmt: skip


def date_format(rng: random.Random, lang: str) -> Raw:
    d = date(2020, 1, 1) + timedelta(days=rng.randint(0, 3650))
    fmt = rng.choice(("YYYY-MM-DD", "DD/MM/YYYY", "MM/DD/YYYY", "YYYY.MM.DD"))
    out = (
        fmt.replace("YYYY", f"{d.year}")
        .replace("MM", f"{d.month:02d}")
        .replace("DD", f"{d.day:02d}")
    )
    if lang == "en":
        return exact(
            f"Convert the date {EN_MONTHS[d.month - 1]} {d.day}, {d.year} to the format {fmt}. "
            "Answer with only the date.",
            out,
        )
    return exact(
        f"다음 날짜를 {fmt} 형식으로 바꿔 쓰세요: {d.year}년 {d.month}월 {d.day}일. 날짜만 답하세요.",
        out,
    )


def acronym(rng: random.Random, lang: str) -> Raw:
    words = rng.sample(EN_WORDS, rng.randint(3, 4))
    out = "".join(w[0].upper() for w in words)
    phrase = " ".join(words)
    if lang == "en":
        return exact(
            f"Take the first letter of each word in '{phrase}' and write the letters in capitals "
            "without spaces. Answer with only the result.",
            out,
        )
    return exact(
        f"'{phrase}'에서 각 단어의 첫 글자를 따서 공백 없이 대문자로 이어 쓰세요. 결과만 답하세요.",
        out,
    )


def sort_letters(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    out = "".join(sorted(w))
    if out == w:
        return sort_letters(rng, lang)
    if lang == "en":
        return exact(
            f"Sort the letters of the word '{w}' in alphabetical order. Answer with only the result.",
            out,
        )
    return exact(f"다음 영어 단어의 글자를 알파벳 순서로 정렬하세요: '{w}'. 결과만 답하세요.", out)


# -------------------------------------------------------------------------- classify


def even_odd(rng: random.Random, lang: str) -> Raw:
    n = rng.randint(10, 999)
    en_label, ko_label = ("even", "짝수") if n % 2 == 0 else ("odd", "홀수")
    if lang == "en":
        return choice(f"Is {n} even or odd? Answer with one word.", en_label, ("even", "odd"))
    return choice(
        f"다음 수는 짝수인가요, 홀수인가요? 수: {n}. 한 단어로만 답하세요.",
        ko_label,
        ("짝수", "홀수"),
    )


def larger_number(rng: random.Random, lang: str) -> Raw:
    a, b = rng.sample(range(11, 999), 2)
    big = str(max(a, b))
    if lang == "en":
        return choice(
            f"Which is larger: {a} or {b}? Answer with only the number.", big, (str(a), str(b))
        )
    return choice(
        f"다음 두 수 중 더 큰 수는 무엇인가요: {a}, {b}. 숫자만 답하세요.", big, (str(a), str(b))
    )


def sign_of(rng: random.Random, lang: str) -> Raw:
    n = rng.choice([v for v in range(-60, 61) if v != 0])
    en_label, ko_label = ("positive", "양수") if n > 0 else ("negative", "음수")
    if lang == "en":
        return choice(
            f"Is the number {n} positive or negative? Answer with one word.",
            en_label,
            ("positive", "negative"),
        )
    return choice(
        f"다음 수는 양수인가요, 음수인가요? 수: {n}. 한 단어로만 답하세요.",
        ko_label,
        ("양수", "음수"),
    )


def vowel_or_consonant(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    vowel = w[0] in "aeiou"
    if lang == "en":
        return choice(
            f"Does the word '{w}' start with a vowel or a consonant? Answer with one word.",
            "vowel" if vowel else "consonant",
            ("vowel", "consonant"),
        )
    return choice(
        f"다음 영어 단어는 모음으로 시작하나요, 자음으로 시작하나요? 단어: '{w}'. 한 단어로만 답하세요.",
        "모음" if vowel else "자음",
        ("모음", "자음"),
    )


def _is_prime(n: int) -> bool:
    return n > 1 and all(n % d for d in range(2, int(n**0.5) + 1))


def prime_check(rng: random.Random, lang: str) -> Raw:
    want_prime = rng.random() < 0.5
    while True:
        n = rng.randint(21, 199)
        if _is_prime(n) == want_prime:
            break
    if lang == "en":
        return _yes_no("en", f"Is {n} a prime number? Answer 'yes' or 'no'.", want_prime)
    return _yes_no(
        "ko", f"다음 수는 소수인가요? 수: {n}. '예' 또는 '아니오'로만 답하세요.", want_prime
    )


_PALINDROMES = ("level", "radar", "rotor", "civic", "refer", "kayak", "madam", "noon", "deified",
                "racecar", "stats", "solos", "tenet", "reviver", "repaper")  # fmt: skip


def palindrome_check(rng: random.Random, lang: str) -> Raw:
    kind = rng.choice(("word", "number"))
    if kind == "word":
        want = rng.random() < 0.5
        w = rng.choice(_PALINDROMES if want else EN_WORDS)
        subject_en, kind_ko = f"the word '{w}'", "단어"
    else:
        want = rng.random() < 0.5
        while True:
            n = rng.randint(100, 99999)
            if (str(n) == str(n)[::-1]) == want:
                break
        w = str(n)
        subject_en, kind_ko = f"the number {n}", "수"
    if lang == "en":
        return _yes_no(
            "en",
            f"Does {subject_en} read the same backwards as forwards? Answer 'yes' or 'no'.",
            want,
        )
    return _yes_no(
        "ko",
        f"다음 {kind_ko}를 거꾸로 읽으면 원래와 똑같나요? {kind_ko}: {w}. '예' 또는 '아니오'로만 답하세요.",
        want,
    )


def leap_year(rng: random.Random, lang: str) -> Raw:
    y = rng.randint(1600, 2100)
    if lang == "en":
        return _yes_no(
            "en", f"Is the year {y} a leap year? Answer 'yes' or 'no'.", calendar.isleap(y)
        )
    return _yes_no(
        "ko", f"{y}년은 윤년인가요? '예' 또는 '아니오'로만 답하세요.", calendar.isleap(y)
    )


def triangle_type(rng: random.Random, lang: str) -> Raw:
    kind = rng.choice(("equilateral", "isosceles", "scalene"))
    while True:
        a = rng.randint(3, 15)
        if kind == "equilateral":
            sides = (a, a, a)
        elif kind == "isosceles":
            b = rng.randint(2, 2 * a - 1)
            if b == a:
                continue
            sides = (a, a, b)
        else:
            b, c = rng.randint(3, 15), rng.randint(3, 15)
            if len({a, b, c}) < 3 or a + b <= c or a + c <= b or b + c <= a:
                continue
            sides = (a, b, c)
        break
    sides = tuple(rng.sample(sides, 3))
    if lang == "en":
        return choice(
            f"A triangle has sides of {sides[0]}, {sides[1]} and {sides[2]} cm. Is it equilateral, "
            "isosceles, or scalene? Answer with one word.",
            kind,
            ("equilateral", "isosceles", "scalene"),
        )
    ko = {"equilateral": "정삼각형", "isosceles": "이등변삼각형", "scalene": "부등변삼각형"}
    return choice(
        f"세 변의 길이가 {sides[0]}cm, {sides[1]}cm, {sides[2]}cm인 삼각형은 정삼각형, 이등변삼각형, "
        "부등변삼각형 중 무엇인가요? 한 단어로만 답하세요.",
        ko[kind],
        tuple(ko.values()),
    )


def divisible_check(rng: random.Random, lang: str) -> Raw:
    d = rng.choice((3, 4, 6, 9))
    want = rng.random() < 0.5
    k = rng.randint(30, 400)
    n = d * k if want else d * k + rng.randint(1, d - 1)
    if lang == "en":
        return _yes_no("en", f"Is {n} divisible by {d}? Answer 'yes' or 'no'.", n % d == 0)
    return _yes_no(
        "ko",
        f"다음 수는 {josa(str(d), '으로', '로')} 나누어떨어지나요? 수: {n}. '예' 또는 '아니오'로만 답하세요.",
        n % d == 0,
    )


def anagram_check(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    letters = list(w)
    want = rng.random() < 0.5
    other = letters[:]
    if not want:
        i = rng.randrange(len(other))
        other[i] = rng.choice([c for c in "abcdefghijklmnopqrstuvwxyz" if c != other[i]])
    rng.shuffle(other)
    o = "".join(other)
    if o == w:
        return anagram_check(rng, lang)
    answer = sorted(o) == sorted(w)
    if lang == "en":
        return _yes_no(
            "en",
            f"Are '{w}' and '{o}' made of exactly the same letters (anagrams of each other)? "
            "Answer 'yes' or 'no'.",
            answer,
        )
    return _yes_no(
        "ko",
        f"'{w}'와 '{o}'는 정확히 같은 글자들로 이루어져 있나요(서로 철자를 바꾼 말)? "
        "'예' 또는 '아니오'로만 답하세요.",
        answer,
    )


# ------------------------------------------------------------------------- reasoning


def arithmetic_sequence(rng: random.Random, lang: str) -> Raw:
    a, d = rng.randint(1, 20), rng.randint(2, 9)
    terms = [a + i * d for i in range(4)]
    shown = ", ".join(str(t) for t in terms)
    return num(
        pick(lang, f"What comes next in the sequence: {shown}, ? Answer with only the number.",
             f"수열의 다음 수는 무엇인가요: {shown}, ? 숫자만 답하세요."), a + 4 * d)  # fmt: skip


def day_after(rng: random.Random, lang: str) -> Raw:
    i, k = rng.randrange(7), rng.randint(1, 3)
    if lang == "en":
        return contains(
            f"If today is {EN_DAYS[i].capitalize()}, what day of the week will it be in {k} days? "
            "Answer with one word.",
            EN_DAYS[(i + k) % 7],
        )
    return contains(
        f"오늘이 {KO_DAYS[i]}이라면 {k}일 뒤는 무슨 요일인가요? 요일만 답하세요.",
        KO_DAYS[(i + k) % 7],
    )


def month_after(rng: random.Random, lang: str) -> Raw:
    while True:
        i, k = rng.randrange(12), rng.randint(1, 5)
        target = (i + k) % 12
        if lang == "en" or target + 1 > 2:  # "2월" is inside "12월": avoid references that nest
            break
    if lang == "en":
        return contains(
            f"Which month comes {k} months after {EN_MONTHS[i]}? Answer with only the month.",
            EN_MONTHS[target].lower(),
        )
    return contains(f"{i + 1}월에서 {k}개월 뒤는 몇 월인가요? 월만 답하세요.", f"{target + 1}월")


def count_vowels(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    n = sum(ch in "aeiou" for ch in w)
    return num(
        pick(lang, f"How many vowels (a, e, i, o, u) are in the word '{w}'? Answer with only the number.",
             f"영어 단어 '{w}'에는 모음(a, e, i, o, u)이 몇 개 있나요? 숫자만 답하세요."), n)  # fmt: skip


def next_letter(rng: random.Random, lang: str) -> Raw:
    letter = rng.choice("abcdefghijklmnopqrstuvwxy")
    nxt = chr(ord(letter) + 1)
    return exact(
        pick(lang, f"Which letter comes right after '{letter.upper()}' in the English alphabet? Answer with one letter.",
             f"영어 알파벳에서 '{letter.upper()}' 바로 다음에 오는 글자는 무엇인가요? 한 글자로만 답하세요."), nxt)  # fmt: skip


def run_snippet(code: str) -> str:
    """Executes a template-built snippet (our own code, a few builtins only) and returns stdout."""
    namespace = {"__builtins__": {"print": print, "sum": sum, "len": len, "set": set, "max": max,
                                  "min": min, "range": range, "sorted": sorted}}  # fmt: skip
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        exec(code, namespace)
    return buffer.getvalue().strip()


def python_item(lang: str, code: str) -> Raw:
    output = run_snippet(code)
    prompt = pick(
        lang,
        f"What does this Python code print? `{code}` Answer with only the output.",
        f"다음 파이썬 코드의 출력은 무엇인가요? `{code}` 출력만 답하세요.",
    )
    return Raw(prompt, "number", (str(int(output)),))


def python_slice_sum(rng: random.Random, lang: str) -> Raw:
    values = [rng.randint(1, 30) for _ in range(rng.randint(4, 6))]
    i = rng.randint(0, 2)
    j = rng.randint(i + 2, len(values))
    return python_item(lang, f"x = {values}; print(sum(x[{i}:{j}]))")


def python_len_set(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    return python_item(lang, f"print(len(set('{w}')))")


def python_count_index(rng: random.Random, lang: str) -> Raw:
    w = rng.choice(EN_WORDS)
    c, d = rng.choice(w), rng.choice(w)
    return python_item(lang, f"s = '{w}'; print(s.count('{c}') + s.index('{d}'))")


def python_range_sum(rng: random.Random, lang: str) -> Raw:
    a, b, k = rng.randint(1, 5), rng.randint(12, 30), rng.randint(2, 5)
    return python_item(lang, f"print(sum(i for i in range({a}, {b}) if i % {k} == 0))")


def python_spread(rng: random.Random, lang: str) -> Raw:
    values = [rng.randint(1, 40) for _ in range(rng.randint(4, 6))]
    return python_item(lang, f"x = {values}; print(max(x) - min(x))")


def ordering_puzzle(rng: random.Random, lang: str) -> Raw:
    names = rng.sample(EN_NAMES if lang == "en" else KO_NAMES, 4)  # names[0] is the tallest
    statements = []
    for taller, shorter in zip(names, names[1:], strict=False):
        if lang == "en":
            statements.append(
                f"{taller} is taller than {shorter}."
                if rng.random() < 0.5
                else f"{shorter} is shorter than {taller}."
            )
        else:
            statements.append(
                f"{josa(taller, '은', '는')} {shorter}보다 키가 큽니다."
                if rng.random() < 0.5
                else f"{josa(shorter, '은', '는')} {taller}보다 키가 작습니다."
            )
    rng.shuffle(statements)
    asks = {
        "tallest": (0, "Who is the tallest?", "가장 키가 큰 사람은 누구인가요?"),
        "shortest": (3, "Who is the shortest?", "가장 키가 작은 사람은 누구인가요?"),
        "second tallest": (1, "Who is the second tallest?", "키가 두 번째로 큰 사람은 누구인가요?"),
        "second shortest": (
            2,
            "Who is the second shortest?",
            "키가 두 번째로 작은 사람은 누구인가요?",
        ),
    }
    index, en_q, ko_q = asks[rng.choice(list(asks))]
    prompt = (
        " ".join(statements) + " " + en_q + " Answer with one name."
        if lang == "en"
        else " ".join(statements) + " " + ko_q + " 이름만 답하세요."
    )
    return choice(prompt, names[index], tuple(names))


def weekday_far(rng: random.Random, lang: str) -> Raw:
    i, n = rng.randrange(7), rng.randint(10, 60)
    if lang == "en":
        return contains(
            f"If today is {EN_DAYS[i].capitalize()}, what day of the week will it be in {n} days? "
            "Answer with one word.",
            EN_DAYS[(i + n) % 7],
        )
    return contains(
        f"오늘이 {KO_DAYS[i]}이라면 {n}일 뒤는 무슨 요일인가요? 요일만 답하세요.",
        KO_DAYS[(i + n) % 7],
    )


def growing_sequence(rng: random.Random, lang: str) -> Raw:
    kind = rng.choice(("quadratic", "geometric", "fibonacci"))
    if kind == "quadratic":
        a, d, e = rng.randint(1, 10), rng.randint(1, 5), rng.randint(1, 3)
        terms, step = [a], d
        for _ in range(4):
            terms.append(terms[-1] + step)
            step += e
        answer = terms[-1] + step
    elif kind == "geometric":
        a, r = rng.randint(2, 5), rng.randint(2, 4)
        terms = [a * r**i for i in range(4)]
        answer = a * r**4
    else:
        a, b = rng.randint(1, 6), rng.randint(2, 8)
        terms = [a, b]
        for _ in range(3):
            terms.append(terms[-1] + terms[-2])
        answer = terms[-1] + terms[-2]
    shown = ", ".join(str(t) for t in terms)
    return num(
        pick(lang, f"What number comes next in the sequence: {shown}, ? Answer with only the number.",
             f"수열의 다음 수는 무엇인가요: {shown}, ? 숫자만 답하세요."), answer)  # fmt: skip


# ----------------------------------------------------------------------------- cells

_SUBS: dict[tuple[str, str], list[Callable[[random.Random, str], Raw]]] = {
    ("factual", "easy"): [capital_of, element_symbol, continent_of],
    ("factual", "hard"): [
        currency_via_capital,
        element_by_number,
        atomic_number,
        continent_via_capital,
    ],
    ("math", "easy"): [add_sub, multiply, divide, percent_of],
    ("math", "hard"): [
        avg_speed,
        consecutive_sum,
        discount,
        work_rate,
        ages,
        linear_word,
        rectangle_area,
        fill_tank,
    ],  # fmt: skip
    ("transform", "easy"): [
        reverse_korean_word,
        uppercase_word,
        drop_first_letter,
        words_to_digits,
    ],
    ("transform", "hard"): [
        reverse_upper,
        remove_vowels,
        to_binary,
        to_roman,
        date_format,
        acronym,
        sort_letters,
    ],  # fmt: skip
    ("classify", "easy"): [even_odd, larger_number, sign_of, vowel_or_consonant],
    ("classify", "hard"): [
        prime_check,
        palindrome_check,
        leap_year,
        triangle_type,
        divisible_check,
        anagram_check,
    ],  # fmt: skip
    ("reasoning", "easy"): [arithmetic_sequence, day_after, month_after, count_vowels, next_letter],
    ("reasoning", "hard"): [
        python_slice_sum,
        python_len_set,
        python_count_index,
        python_range_sum,
        python_spread,
        ordering_puzzle,
        weekday_far,
        growing_sequence,
    ],  # fmt: skip
}

CELLS: dict[Cell, list[Gen]] = {
    (lang, category, difficulty): [partial(sub, lang=lang) for sub in subs]
    for (category, difficulty), subs in _SUBS.items()
    for lang in ("en", "ko")
}

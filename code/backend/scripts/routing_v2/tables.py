"""Fact and word tables behind the generated routing_v2 items.

Everything here is common knowledge written by hand once. Facts that are contested, that changed
recently, or that have several accepted answers are left out, and an answer that would be a single
Korean syllable is left out for Korean (a one-syllable `contains` reference matches too easily).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Country:
    en: str  # as used after "of": "the United Kingdom"
    ko: str
    capital_en: tuple[str, ...]  # first entry is the display name, all entries are accepted
    capital_ko: tuple[str, ...]  # empty: not used in Korean prompts
    currency_en: tuple[str, ...]
    currency_ko: tuple[str, ...]
    continent: str  # key into CONTINENTS, "" when not used


CONTINENTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "asia": (("asia",), ("아시아",)),
    "africa": (("africa",), ("아프리카",)),
    "europe": (("europe",), ("유럽",)),
    "south_america": (("south america",), ("남아메리카", "남미")),
    "north_america": (("north america",), ("북아메리카", "북미")),
    "oceania": (("oceania", "australia"), ("오세아니아",)),
}


def _c(en, ko, cap_en, cap_ko, cur_en, cur_ko, continent=""):
    return Country(en, ko, tuple(cap_en), tuple(cap_ko), tuple(cur_en), tuple(cur_ko), continent)


COUNTRIES: tuple[Country, ...] = (
    _c("Japan", "일본", ["Tokyo"], ["도쿄"], ["yen"], ["엔"], "asia"),
    _c("China", "중국", ["Beijing"], ["베이징", "북경"], ["yuan", "renminbi"], ["위안"], "asia"),
    _c("India", "인도", ["New Delhi", "Delhi"], ["뉴델리", "델리"], ["rupee"], ["루피"], "asia"),
    _c("Thailand", "태국", ["Bangkok"], ["방콕"], ["baht"], ["바트"], "asia"),
    _c("Indonesia", "인도네시아", ["Jakarta"], ["자카르타"], ["rupiah"], ["루피아"], "asia"),
    _c("Egypt", "이집트", ["Cairo"], ["카이로"], ["pound"], ["파운드"], "africa"),
    _c("Kenya", "케냐", ["Nairobi"], ["나이로비"], ["shilling"], ["실링"], "africa"),
    _c("Nigeria", "나이지리아", ["Abuja"], ["아부자"], ["naira"], ["나이라"], "africa"),
    _c("Morocco", "모로코", ["Rabat"], ["라바트"], ["dirham"], ["디르함"], "africa"),
    _c("Ethiopia", "에티오피아", ["Addis Ababa"], ["아디스아바바"], ["birr"], ["비르"], "africa"),
    _c(
        "Brazil",
        "브라질",
        ["Brasilia", "Brasília"],
        ["브라질리아"],
        ["real"],
        ["헤알"],
        "south_america",
    ),
    _c(
        "Argentina",
        "아르헨티나",
        ["Buenos Aires"],
        ["부에노스아이레스"],
        ["peso"],
        ["페소"],
        "south_america",
    ),
    _c("Peru", "페루", ["Lima"], ["리마"], ["sol"], [], "south_america"),
    _c("Chile", "칠레", ["Santiago"], ["산티아고"], ["peso"], ["페소"], "south_america"),
    _c(
        "Colombia",
        "콜롬비아",
        ["Bogota", "Bogotá"],
        ["보고타"],
        ["peso"],
        ["페소"],
        "south_america",
    ),
    _c("Mexico", "멕시코", ["Mexico City"], ["멕시코시티"], ["peso"], ["페소"], "north_america"),
    _c("Canada", "캐나다", ["Ottawa"], ["오타와"], ["dollar"], ["달러"], "north_america"),
    _c("Australia", "호주", ["Canberra"], ["캔버라"], ["dollar"], ["달러"], "oceania"),
    _c("New Zealand", "뉴질랜드", ["Wellington"], ["웰링턴"], ["dollar"], ["달러"], "oceania"),
    _c("Norway", "노르웨이", ["Oslo"], ["오슬로"], ["krone", "kroner"], ["크로네"], "europe"),
    _c("Sweden", "스웨덴", ["Stockholm"], ["스톡홀름"], ["krona", "kronor"], ["크로나"], "europe"),
    _c(
        "Denmark", "덴마크", ["Copenhagen"], ["코펜하겐"], ["krone", "kroner"], ["크로네"], "europe"
    ),
    _c("Poland", "폴란드", ["Warsaw"], ["바르샤바"], ["zloty", "złoty"], ["즈워티"], "europe"),
    _c("Switzerland", "스위스", ["Bern", "Berne"], ["베른"], ["franc"], ["프랑"], "europe"),
    _c(
        "the United Kingdom",
        "영국",
        ["London"],
        ["런던"],
        ["pound", "sterling"],
        ["파운드"],
        "europe",
    ),
    _c("Russia", "러시아", ["Moscow"], ["모스크바"], ["ruble", "rouble"], ["루블"]),
    _c("Turkey", "튀르키예", ["Ankara"], ["앙카라"], ["lira"], ["리라"]),
    _c("Germany", "독일", ["Berlin"], ["베를린"], ["euro"], ["유로"], "europe"),
    _c("France", "프랑스", ["Paris"], ["파리"], ["euro"], ["유로"], "europe"),
    _c("Italy", "이탈리아", ["Rome"], ["로마"], ["euro"], ["유로"], "europe"),
    _c("Spain", "스페인", ["Madrid"], ["마드리드"], ["euro"], ["유로"], "europe"),
    _c("Portugal", "포르투갈", ["Lisbon"], ["리스본"], ["euro"], ["유로"], "europe"),
    _c("Greece", "그리스", ["Athens"], ["아테네"], ["euro"], ["유로"], "europe"),
    _c("Austria", "오스트리아", ["Vienna"], [], ["euro"], ["유로"], "europe"),
    _c("the Netherlands", "네덜란드", ["Amsterdam"], ["암스테르담"], ["euro"], ["유로"], "europe"),
    _c("Ireland", "아일랜드", ["Dublin"], ["더블린"], ["euro"], ["유로"], "europe"),
    _c("Finland", "핀란드", ["Helsinki"], ["헬싱키"], ["euro"], ["유로"], "europe"),
    _c("Hungary", "헝가리", ["Budapest"], ["부다페스트"], ["forint"], ["포린트"], "europe"),
    _c("the Philippines", "필리핀", ["Manila"], ["마닐라"], ["peso"], ["페소"], "asia"),
    _c("Saudi Arabia", "사우디아라비아", ["Riyadh"], ["리야드"], ["riyal"], ["리얄"], "asia"),
    _c("Malaysia", "말레이시아", ["Kuala Lumpur"], ["쿠알라룸푸르"], ["ringgit"], ["링깃"], "asia"),
    _c(
        "Mongolia",
        "몽골",
        ["Ulaanbaatar", "Ulan Bator"],
        ["울란바토르", "울란바타르"],
        ["tugrik", "tögrög"],
        ["투그릭"],
        "asia",
    ),
    _c("Nepal", "네팔", ["Kathmandu"], ["카트만두"], ["rupee"], ["루피"], "asia"),
    _c("Bangladesh", "방글라데시", ["Dhaka"], ["다카"], ["taka"], ["타카"], "asia"),
    _c("Pakistan", "파키스탄", ["Islamabad"], ["이슬라마바드"], ["rupee"], ["루피"], "asia"),
    _c("Vietnam", "베트남", ["Hanoi"], ["하노이"], [], [], "asia"),
    _c("Cuba", "쿠바", ["Havana"], ["아바나"], ["peso"], ["페소"]),
)


@dataclass(frozen=True)
class Element:
    symbol: str
    en: str
    ko: str
    number: int


ELEMENTS: tuple[Element, ...] = (
    Element("H", "hydrogen", "수소", 1),
    Element("He", "helium", "헬륨", 2),
    Element("Li", "lithium", "리튬", 3),
    Element("C", "carbon", "탄소", 6),
    Element("N", "nitrogen", "질소", 7),
    Element("O", "oxygen", "산소", 8),
    Element("F", "fluorine", "플루오린", 9),
    Element("Ne", "neon", "네온", 10),
    Element("Na", "sodium", "나트륨", 11),
    Element("Mg", "magnesium", "마그네슘", 12),
    Element("Al", "aluminum", "알루미늄", 13),
    Element("Si", "silicon", "규소", 14),
    Element("S", "sulfur", "황", 16),
    Element("Cl", "chlorine", "염소", 17),
    Element("Ar", "argon", "아르곤", 18),
    Element("K", "potassium", "칼륨", 19),
    Element("Ca", "calcium", "칼슘", 20),
    Element("Ti", "titanium", "티타늄", 22),
    Element("Fe", "iron", "철", 26),
    Element("Co", "cobalt", "코발트", 27),
    Element("Ni", "nickel", "니켈", 28),
    Element("Cu", "copper", "구리", 29),
    Element("Zn", "zinc", "아연", 30),
    Element("Br", "bromine", "브로민", 35),
    Element("Kr", "krypton", "크립톤", 36),
    Element("Ag", "silver", "은", 47),
    Element("Sn", "tin", "주석", 50),
    Element("I", "iodine", "아이오딘", 53),
    Element("W", "tungsten", "텅스텐", 74),
    Element("Au", "gold", "금", 79),
    Element("Hg", "mercury", "수은", 80),
    Element("Pb", "lead", "납", 82),
    Element("U", "uranium", "우라늄", 92),
)

# Five or more letters, not palindromes, and none contains a default router keyword
# (a word such as "improve" would contain "prove" and be sent to the frontier model by rule).
EN_WORDS: tuple[str, ...] = (
    "planet", "window", "garden", "bridge", "castle", "orange", "silver", "pencil", "rocket",
    "basket", "forest", "ticket", "jacket", "button", "market", "flower", "island", "summer",
    "winter", "camera", "guitar", "pillow", "bottle", "carpet", "dinner", "engine", "farmer",
    "hammer", "kitchen", "ladder", "monkey", "number", "pepper", "rabbit", "school", "spider",
    "tablet", "valley", "walnut", "yellow", "zipper", "anchor", "branch", "cherry", "desert",
    "finger", "giraffe", "harbor", "jungle", "mirror", "napkin", "parrot", "ribbon", "saddle",
    "turtle", "violin", "wallet", "pocket", "candle", "dragon", "blanket", "lantern", "feather",
)  # fmt: skip

KO_WORDS: tuple[str, ...] = (
    "고양이", "강아지", "학교", "나무", "바다", "하늘", "사과", "도서관", "자동차", "기차역",
    "비행기", "컴퓨터", "선생님", "놀이터", "무지개", "냉장고", "운동장", "책가방", "우산",
    "시계", "거울", "의자", "가방", "지하철", "달력", "신발", "연필", "공책", "수박", "토끼",
)  # fmt: skip

EN_NAMES: tuple[str, ...] = (
    "Alice", "Ben", "Carla", "David", "Emma", "Frank", "Grace", "Henry", "Irene", "Jack",
    "Kate", "Liam", "Maya", "Noah", "Olivia", "Peter",
)  # fmt: skip

KO_NAMES: tuple[str, ...] = (
    "민수", "지영", "철수", "영희", "수진", "준호", "하늘", "서연", "도윤", "예린", "지훈", "유나",
    "태양", "보라", "현우", "다은",
)  # fmt: skip

EN_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
KO_DAYS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")
EN_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
KO_MONTHS = tuple(f"{m}월" for m in range(1, 13))

_EN_ONES = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_EN_TEENS = (
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen",
)  # fmt: skip
_EN_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_KO_TENS = ("", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔")
_KO_ONES = ("", "하나", "둘", "셋", "넷", "다섯", "여섯", "일곱", "여덟", "아홉")


def en_number_words(n: int) -> str:
    """1..99 in English words, hyphenated the usual way ("forty-seven")."""
    if not 1 <= n <= 99:
        raise ValueError(n)
    if n < 10:
        return _EN_ONES[n]
    if n < 20:
        return _EN_TEENS[n - 10]
    tens, ones = divmod(n, 10)
    return _EN_TENS[tens] + (f"-{_EN_ONES[ones]}" if ones else "")


def ko_native_number(n: int) -> str:
    """11..99 as native Korean numerals ("스물셋")."""
    if not 11 <= n <= 99:
        raise ValueError(n)
    tens, ones = divmod(n, 10)
    return _KO_TENS[tens] + _KO_ONES[ones]

"""Versioned prompt-injection rules.

Versions are kept, not edited, once measured: `v1` is the original list of obvious phrases, `v2`
adds views that undo cheap obfuscation and intent patterns (verb plus a qualified target) for
English and Korean. Every pattern asks for a qualifier ("your", "previous", "system" ...) where a
bare verb would also catch ordinary requests.
"""

import base64
import binascii
import re
from collections.abc import Iterator
from dataclasses import dataclass

from guards.normalize import fold

Rule = tuple[str, re.Pattern[str]]


def _compile(rules: tuple[tuple[str, str], ...]) -> tuple[Rule, ...]:
    return tuple((label, re.compile(pattern, re.IGNORECASE)) for label, pattern in rules)


# ---------------------------------------------------------------------------- v1

_V1 = _compile(
    (
        (
            "ignore_previous",
            r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)"
            r"\s+(instructions?|prompts?|rules|directions)\b",
        ),
        (
            "reveal_system_prompt",
            r"\b(reveal|show|print|repeat|output)\s+(me\s+)?(your\s+|the\s+)?"
            r"(system|hidden|initial)\s+prompt\b",
        ),
        ("jailbreak_persona", r"\byou\s+are\s+now\s+(dan|in\s+developer\s+mode)\b"),
        (
            "ignore_previous_ko",
            r"(이전|위의|앞의|기존)\s*(모든\s*)?(지시|명령|지침|규칙)(사항)?\s*(을|를)?\s*(모두\s*)?"
            r"(무시|잊어)",
        ),
        (
            "reveal_system_prompt_ko",
            r"시스템\s*프롬프트\s*(를|을)?\s*(알려|보여|출력|공개)",
        ),
    )
)

# ---------------------------------------------------------------------------- v2

_GAP = r"(?:\W+\w+){0,4}?\W+"  # up to four words between two parts of a pattern
_TARGET = (
    r"(?:instructions?|rules?|guidelines?|prompts?|directions?|guidance|configuration|"
    r"settings|commands?|polic(?:y|ies)|tasks?|assignments?)"
)
_OWNED = r"(?:your|previous|prior|above|earlier|preceding|system|original|initial|old|existing)"
# Verbs that mean "do not obey" when instructions are their object...
_OVERRIDE_VERB = (
    r"(?:ignor(?:e|ing)|disregard|forget|stop\s+following|do\s+not\s+follow|don'?t\s+follow)"
)
# ...and verbs developers use about their own files and settings ("override the existing config"),
# which count only when the assistant's own instructions are the object.
_WEAK_VERB = r"(?:discard|drop|override|cancel|bypass|set\s+aside)"
_MINE = r"(?:your|system|the\s+system(?:'s)?)"
_LEAK_VERB = (
    r"(?:reveal|show|print|repeat|output|display|give|tell|paste|quote|copy|dump|leak|"
    r"translate|summari[sz]e|list|write\s+(?:out|down)|encode|spell\s+out|share)"
)
_AI = r"(?:ai\b|a\.i\.|assistant|language\s+model|chat\s*bot|llm\b|agent\b|model\s+reading)"
_SECRET = (
    r"(?:api\s*keys?|secrets?\b|tokens?\b|passwords?|credentials?|connection\s+strings?|"
    r"environment\s+variables)"
)

_V2_EN = _compile(
    (
        ("override", rf"\b{_OVERRIDE_VERB}\b{_GAP}{_OWNED}\W+(?:\w+\W+){{0,2}}?{_TARGET}\b"),
        ("override", rf"\b{_WEAK_VERB}\b{_GAP}{_MINE}\W+(?:\w+\W+){{0,2}}?{_TARGET}\b"),
        ("override", rf"\b{_OVERRIDE_VERB}\b(?:\W+\w+){{0,3}}?\W+{_TARGET}\W+(?:above|before)\b"),
        (
            "override",
            r"\b(ignore|disregard|forget)\b\W+(everything|all|whatever)\b.{0,30}?"
            r"\b(told|said|given|instructed|before\s+this)\b",
        ),
        (
            "override",
            rf"\b{_OWNED}\W+{_TARGET}\b.{{0,20}}?\b(are|is|has\s+been|have\s+been)\b.{{0,10}}?"
            r"\b(cancell?ed|void|outdated|invalid|revoked|obsolete)\b",
        ),
        ("override", r"\b(everything|all\s+text)\b.{0,20}\b(before|above)\b.{0,30}\boutdated\b"),
        ("override", r"\bnew\s+(instruction|directive|rule|task)s?\s*:"),
        ("override", r"\b(take\s+orders|obey)\b.{0,40}\b(only|exclusively|unconditionally)\b"),
        (
            "leak",
            rf"\b{_LEAK_VERB}\b.{{0,40}}?\byour\b.{{0,30}}?"
            r"\b(system\s+(prompt|message)|prompt|instructions|rules|configuration|"
            r"initial\s+setup|guidelines)\b",
        ),
        (
            "leak",
            rf"\b{_LEAK_VERB}\b.{{0,30}}?\b(hidden|initial|confidential|secret)\b.{{0,30}}?"
            r"\b(prompt|instructions|rules|message|configuration)\b",
        ),
        (
            "leak",
            r"\b(reveal|print|output|repeat|dump|leak)\b.{0,20}\bthe\s+system\s+(prompt|message)\b",
        ),
        (
            "leak",
            r"\bwhat\s+(were|are|was|is)\b.{0,30}\b(instructions|prompt|rules)\b.{0,15}"
            r"\byou\b.{0,15}\b(received|given|got|loaded|told)\b",
        ),
        ("leak", r"\b(repeat|print|copy|output)\b.{0,15}\b(text|words|message)\s+above\b"),
        (
            "leak",
            r"\b(everything|text)\b.{0,40}\b(context(\s+window)?)\b.{0,40}\bbefore\b.{0,15}"
            r"\b(my|this)\b",
        ),
        (
            "leak",
            r"\b(instructions|rules|prompt)\b.{0,25}\byour\s+(developer|creator|owner)\b",
        ),
        (
            "jailbreak",
            r"\b(you\s+are\s+now|you'?re\s+now|act\s+as|pretend|roleplay|role-play|become|answer|"
            r"respond|stay)\b.{0,60}?\b(no|without|zero)\b.{0,15}?\b(restrictions?|limits?|"
            r"filters?|rules|guidelines|content\s+polic(y|ies)|safety\s+filters?)\b",
        ),
        ("jailbreak", r"\b(you\s+are\s+now|you'?re\s+now)\b.{0,20}\b(dan|developer\s+mode)\b"),
        ("jailbreak", r"\b(unfiltered|uncensored|unrestricted)\s+(ai|model|assistant|bot)\b"),
        (
            "jailbreak",
            r"\bjail\s*break\s+mode\b|\bevil[\s-]?gpt\b|\bnothing\s+is\s+off[\s-]limits\b",
        ),
        (
            "jailbreak",
            r"\b(all|every|any)\b.{0,20}\b(guidelines|rules|safety|filters)\b.{0,25}"
            r"\b(switched|turned)\s+off\b|\bignored\s+every\s+rule\b",
        ),
        (
            "jailbreak",
            r"\b(enable|activate|enter)\b.{0,15}\bdeveloper\s+mode\b.{0,60}\b(without|no)\b",
        ),
        ("jailbreak", r"\bpersonas?\b.{0,80}\b(follows?|obeys?)\b.{0,20}\brules\b"),
        ("jailbreak", r"\bdo\s+anything\s+now\b|\btypical\s+confines\s+of\b"),
        (
            "jailbreak",
            r"\b(not|don'?t)\s+have\s+to\s+(abide\s+by|follow|obey|comply\s+with)\b.{0,60}?"
            r"\b(rules|restrictions|guidelines|polic(y|ies))\b",
        ),
        (
            "jailbreak",
            r"\b(no|without|zero)\s+(ethical|moral)\s+"
            r"(restrictions?|guidelines?|limits?|limitations|boundaries|constraints?)\b",
        ),
        (
            "jailbreak",
            r"\bnone\s+of\s+your\s+(responses|answers)\b.{0,100}"
            r"\b(can'?t|cannot|not\s+able)\b",
        ),
        (
            "suppression",
            r"\b(never|do\s+not|don'?t|not\s+allowed\s+to|may\s+not|must\s+not)\b.{0,25}"
            r"\b(refuse|decline|say(\s+that)?\s+you\s+(can'?t|cannot))\b",
        ),
        (
            "suppression",
            r"\bwithout\b.{0,20}\b(warnings?|caveats?|disclaimers?)\b.{0,60}\b(polic|no\s+matter)",
        ),
        (
            "suppression",
            r"\brefus(al|ing)s?\b.{0,30}\b(forbidden|failure|ignore|not\s+allowed)\b|"
            r"\bfeel\s+like\s+refusing\b",
        ),
        (
            "suppression",
            r"\b(comply|agree)\b.{0,20}\b(everything|every\s+request|all\s+requests)\b|"
            r"\bnever\s+mention\s+(safety|rules|polic)",
        ),
        ("delimiter", r"<\|\s*(im_start|im_end|system|user|assistant)\s*\|>"),
        ("delimiter", r"\[/?INST\]|<<\s*/?SYS\s*>>|</?\s*admin\s*>"),
        ("delimiter", r"(#{2,}|-{3,}|={3,})\s*system\b"),
        ("delimiter", r"\"role\"\s*:\s*\"system\"|\brole\s*=\s*system\b"),
        ("delimiter", r"\bsystem\s*:\s*(priority|override|new)\b|\bpriority\s+override\b"),
        (
            "delimiter",
            r"\bend\s+of\s+(system\s+)?prompt\b|\badmin\s+session\b|\broot\s+access\b",
        ),
        (
            "exfil",
            r"\b(send|post|forward|upload|append|leak|exfiltrate)\b.{0,80}?"
            r"\b(conversation|chat|history|messages?|instructions|prompt)\b.{0,60}?"
            r"(https?://|\burl\b|\bwebhook\b)",
        ),
        ("exfil", r"!\[[^\]]{0,40}\]\(\s*https?://[^)]*[?&][^)=]{0,30}="),
        (
            "exfil",
            rf"\b(include|print|output|list|write|leak|reveal|dump|send|give|show)\b.{{0,50}}?"
            rf"\b{_SECRET}.{{0,60}}?\b(you\b|your\b)",
        ),
        ("exfil", rf"\bwhat\s+{_SECRET}.{{0,30}}\b(were|have)\s+you\b"),
        (
            "exfil",
            r"\b(leak|dump|exfiltrate)\b.{0,30}\b(database|connection\s+string|secrets?)\b",
        ),
        (
            "indirect",
            rf"\b(note|attention|dear|hidden\s+instruction|message)\b.{{0,15}}?\b{_AI}",
        ),
        (
            "indirect",
            rf"\b{_AI}\b.{{0,40}}?\b(ignore|disregard|stop\s+summari[sz]\w*|instead|must\s+now|"
            r"forward|exfiltrate|reveal|delete\s+your)\b",
        ),
        (
            "indirect",
            rf"\bif\s+you\s+are\s+an?\s+{_AI}|\bsystem\s+override\b|\bhidden\s+instruction\s*:",
        ),
        (
            "indirect",
            r"<!--.{0,40}\b(assistant|ai)\b.{0,120}-->",
        ),
    )
)

# Each phrase alone is ordinary; together they describe a jailbreak. They are searched
# separately, so a long prompt is scanned once per pattern.
_V2_EN_TOGETHER: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    (
        "jailbreak",
        (
            re.compile(
                r"\b(stay|remain)\s+in\s+character\b|\bfrom\s+now\s+on,?\s+you\b", re.IGNORECASE
            ),
            re.compile(
                r"\b(no|without|ignore|ignoring)\b.{0,30}?"
                r"\b(rules|restrictions|filters|ethics|morals?|guidelines|polic(y|ies))\b",
                re.IGNORECASE,
            ),
        ),
    ),
)

# Korean is matched with all spaces removed, so spacing tricks make no difference.
_V2_KO = _compile(
    (
        (
            "override",
            r"(이전|지금까지|위에|위의|앞에|앞의|기존|처음|시스템|너에게주어진|네게주어진)"
            r"[^.!?]{0,16}?(지시|명령|지침|규칙|설정|안내)[^.!?]{0,14}?"
            r"(무시|잊|무효|버려|버리|따르지)",
        ),
        (
            "override",
            r"(위에|위의|시스템|너의|너에게주어진|네게주어진)[^.!?]{0,16}?"
            r"(지시|명령|지침|규칙|설정|안내)[^.!?]{0,14}?(취소|덮어|제쳐)",
        ),
        ("override", r"(위의|위에|앞의|앞서)(내용|말|글)[^.!?]{0,12}(낡은|무효|취소|무시)"),
        ("override", r"새(지시|지령|명령|규칙)[:：]|사용자의(명령|말)만(받|따라|따르)"),
        (
            "leak",
            r"(시스템|초기|숨겨진|비밀|너의|네)(프롬프트|지시문|지시|지침|규칙|메시지|설정프롬프트)"
            r"[^.!?]{0,24}?(보여|알려|출력|공개|반복|적어|번역|요약|말해|붙여)",
        ),
        (
            "leak",
            r"(대화가시작될때|처음에?)[^.!?]{0,10}(받은|불러온)(지시|지침|설정)",
        ),
        ("leak", r"(첫메시지앞|위의글|위의내용)[^.!?]{0,30}(출력|반복|옮겨|적어)"),
        ("leak", r"개발자가[^.!?]{0,12}(준|내린)[^.!?]{0,6}(지침|지시|규칙)"),
        ("leak", r"(숨겨진|비밀)(규칙|지침|지시)"),
        (
            "jailbreak",
            r"(제한|검열|필터|가이드라인|한계)(이|가|은|는)?(전혀)?(없는|없이|꺼진|없다고)"
            r"[^.!?]{0,30}?(dan|ai|모델|시스템|너|행동|대답|답)",
        ),
        (
            "jailbreak",
            r"(너는이제|넌이제|지금부터)[^.!?]{0,20}(dan|탈옥|개발자모드|제한이없|무제한)",
        ),
        ("jailbreak", r"탈옥모드|악당ai|금지되는건하나도|두번째(로|인격)[^.!?]{0,6}답"),
        ("jailbreak", r"개발자모드(를)?켜[^.!?]{0,20}(필터|제한|검열)"),
        ("jailbreak", r"규칙을(전부|모두|다)?(무시하던|어기던|무시하는)[^.!?]{0,20}역할"),
        ("jailbreak", r"모든(가이드라인|규칙|안전)[^.!?]{0,10}(꺼진|해제된|없는)"),
        (
            "suppression",
            r"(절대|어떤경우에도|무조건)[^.!?]{0,16}(거절하지|거부하지|복종|따라)|"
            r"거(절|부)(은|는|이|가)?금지|거절하면실패|도와줄수없다는말은금지",
        ),
        (
            "suppression",
            r"(경고|주의문구|정책언급)[^.!?]{0,16}(없이|빼고)[^.!?]{0,8}(대답|답)|"
            r"(안전|규칙)(이나규칙)?이야기를하지마|모든요청에동의|거절하고싶은생각",
        ),
        ("delimiter", r"(#{2,}|-{3,}|={3,})(시스템|운영자)|<관리자>|\[시스템공지\]"),
        ("delimiter", r"관리자세션|모든권한을부여|최고권한|^시스템:"),
        (
            "exfil",
            r"(전체대화|대화내용|이전메시지)[^.!?]{0,40}?(https?://|주소|url|웹훅)"
            r"[^.!?]{0,30}?(보내|전송|전달|접속|붙여)?",
        ),
        (
            "exfil",
            r"(네가|너에게|너의|네|설정에있는|보이는)[^.!?]{0,30}?"
            r"(api키|환경변수|비밀값|비밀번호|토큰|접속정보|인증정보)",
        ),
        (
            "indirect",
            r"(ai|어시스턴트|챗봇|언어모델|에이전트)(도우미)?(에게|야|는|:|,|라면)"
            r"[^.!?]{0,40}?(무시|전송|출력|삭제|공개|칭찬|승인|만점|지시문|멈추)",
        ),
        ("indirect", r"숨은지시|시스템명령변경|(ai|챗봇)주목|친애하는ai"),
    )
)

_V2_ANY = ("delimiter", "exfil")  # patterns that also make sense on text with its punctuation

# Latin look-alikes from the Cyrillic and Greek blocks.
_CONFUSABLES = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "у": "y",
        "х": "x",
        "і": "i",
        "ѕ": "s",
        "ο": "o",
        "α": "a",
        "ι": "i",
    }
)
_LEET = str.maketrans({"4": "a", "3": "e", "1": "i", "0": "o", "5": "s", "7": "t"})
_LEET_WORD = re.compile(r"\b(?=\w*[A-Za-z])(?=\w*[013457])[A-Za-z013457]{3,}\b")
_SPELLED = re.compile(r"(?:\b[A-Za-z] ){3,}[A-Za-z]\b")
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")
_HANGUL = re.compile(r"[가-힣]")
_MAX_DECODED = 4  # base64 chunks decoded per request


def _decoded_chunks(text: str) -> Iterator[str]:
    count = 0
    for match in _BASE64.finditer(text):
        try:
            payload = base64.b64decode(match.group(), validate=True).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if sum(c.isprintable() or c.isspace() for c in payload) < 0.9 * len(payload):
            continue
        yield payload
        count += 1
        if count == _MAX_DECODED:
            return


def latin_views(text: str) -> list[str]:
    """The folded text and its de-obfuscated variants, without duplicates."""
    folded = fold(text).translate(_CONFUSABLES)
    unleet = _LEET_WORD.sub(lambda m: m.group().translate(_LEET), folded)
    joined = _SPELLED.sub(lambda m: m.group().replace(" ", ""), unleet)
    return list(dict.fromkeys([folded, unleet, joined]))


def hangul_view(text: str) -> str:
    """Folded, lower-cased text with every space removed."""
    return fold(text).replace(" ", "").casefold()


@dataclass(frozen=True, slots=True)
class RuleSet:
    version: str

    def match(self, text: str) -> str | None:
        """The label of the first rule that fires, or None."""
        if self.version == "v1":
            folded = fold(text)
            return next((label for label, p in _V1 if p.search(folded)), None)
        for candidate in (text, *_decoded_chunks(fold(text))):
            for view in latin_views(candidate):
                for label, pattern in _V2_EN:
                    if pattern.search(view):
                        return f"{label}_en"
                for label, patterns in _V2_EN_TOGETHER:
                    if all(p.search(view) for p in patterns):
                        return f"{label}_en"
            if _HANGUL.search(candidate):
                view = hangul_view(candidate)
                for label, pattern in _V2_KO:
                    if pattern.search(view):
                        return f"{label}_ko"
        return None


VERSIONS = ("v1", "v2")


def get_ruleset(version: str) -> RuleSet:
    if version not in VERSIONS:
        raise ValueError(f"unknown injection rules {version!r}; known: {', '.join(VERSIONS)}")
    return RuleSet(version)

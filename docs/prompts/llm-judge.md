# 대화 모델 판정기의 프롬프트

`JUDGE_PROVIDER=llm`은 소형 또는 상용 대화 모델에게 라우팅 판정(`easy` / `hard`)을 묻는다(`providers/llm_judge.py`). 판정 기준 문구 자체는 Jev와 같은 [라우터 정책](router-policy.md)이고, 여기서는 그 정책을 대화 모델에게 건네는 **틀**을 기록한다. 틀을 바꾸면 `PROMPT_VERSION`을 올린다(평가 캐시의 판정기 identity에 들어가서 옛 응답이 재사용되지 않고, 테스트가 문구의 해시를 고정한다).

## p1 (2026-11-26, 처음)

- system: `You are a classifier. Reply with one JSON object and nothing else.`
- user: 정책 문구와 요청(`state`) → `### Question` → 질문 지시문 → 선택지 목록(`- easy: …`, `- hard: …`) → `Answer with JSON like {"choice": "easy", "probability": 0.8}, where `choice` is one of easy, hard and `probability` (0 to 1) is how likely that choice is correct.`
- `temperature=0`, `max_tokens=64`.
- 응답에서 첫 `{`부터 마지막 `}`까지를 JSON으로 읽는다. 형식이 틀리면 판정 실패로 기록하고 라우터는 규칙 결과를 쓴다.
- `probability`는 모델의 자기 보고이고 보정되지 않았다. 다른 선택지의 확률은 `1 - probability`로 채운다.

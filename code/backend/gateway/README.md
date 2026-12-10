# gateway

FastAPI 게이트웨이. 클라이언트 요청을 받아 가드 → 라우터 → provider 순으로 처리하고 모든 단계를 trace로 남긴다. 요청 한 건의 흐름은 [docs/architecture.md](../../../docs/architecture.md)의 "요청 흐름"에 있다.

## 인증과 요청 한도

모든 보호된 요청은 `Authorization: Bearer <키>`이다. `GATEWAY_API_KEY`는 이름이 `default`인 키이고, 클라이언트마다 다른 키를 `GATEWAY_API_KEYS={"app-a": "...", "app-b": "..."}`로 더한다. 키가 하나도 없으면 전부 401이다. `RATE_LIMIT_PER_MINUTE`를 0보다 크게 두면 **키 이름마다** 60초 창에서 그 수만큼만 받고, 넘으면 429(`rate_limit_error` / `rate_limit_exceeded`)와 `Retry-After`를 돌려준다. 거절한 요청은 세지 않고 모델도 부르지 않는다. 횟수는 프로세스 메모리에 있어서 워커가 여럿이면 실제 한도가 그만큼 커진다. 프로세스를 여럿 띄울 때는 trace 저장소로 PostgreSQL을 쓴다. SQLite는 프로세스 안의 쓰기를 줄 세우지만 다른 프로세스와의 잠금 대기(10초)를 넘기면 그 요청의 기록을 잃고, 느린 디스크에서는 처리량도 제한된다(Docker volume에서 약 100 req/s). Windows에서는 uvicorn `--workers`가 불안정하므로 1개로 띄운다([부하 시험](../../../docs/evals/2026-12-10_load-test.md)).

## 예산 상한

`BUDGET_DAILY_USD`, `BUDGET_MONTHLY_USD`(USD, 0이면 없음)는 **게이트웨이 전체**(모든 키 합산)의 상한이다. 채팅 요청을 처리하기 전에 trace에 기록된 비용(판정 호출 포함)을 더해, 한도에 닿았으면 아무 모델도 부르지 않고 **429**(`type: insufficient_quota`, `code: budget_exceeded`)와 `Retry-After`(기간이 끝날 때까지의 초)를 돌려준다. 하루와 월의 경계는 서버의 시계(컨테이너라면 보통 UTC)이다. 조회 API(`/healthz`, trace, 대시보드)는 계속 된다.

- **정확한 상한이 아니라 제동 장치이다.** 끝난 요청의 비용만 세므로, 판단하는 순간 처리 중이던 요청만큼 넘을 수 있다(요청 하나의 출력은 `MAX_OUTPUT_TOKENS`까지).
- 과금되는 구성 요소에 단가(`*_PRICE_*`)가 없으면 **서버가 켜지지 않는다**. 비용은 단가 × 토큰으로 계산한 추정치이고 제공사의 청구서와 다를 수 있다.
- 비용을 읽지 못하면 요청을 **503**(`budget_unavailable`)으로 거절한다. trace를 쓰지 못한 요청의 비용은 프로세스 메모리에 더해 둔다(재시작하면 사라진다).
- 거절한 요청은 trace에 남지 않는다. 이 평가 도구의 `--budget-usd`와는 별개이다.

## 자기 요청의 trace

`GET /v1/traces/{X-Request-ID}`는 그 요청을 **같은 키 이름**으로 보낸 경우에만 단계 목록(`guard` / `judge` / `router` / `provider` / `output_guard`: 판정, 모델, 토큰, 비용, 지연)을 돌려준다. 다른 키에는 없는 요청과 똑같은 404이다. 요청 본문, 상류 오류 문구, 걸린 가드 규칙(범주만 알림), 분류기 점수는 돌려주지 않는다. 이름이 기록되기 전의 trace는 조회할 수 없다. `TRACE_API_ENABLED=false`로 끈다.

## 대시보드 집계

`GET /v1/dashboard?period=24h|7d|30d&utc_offset_minutes=540`은 **그 키 이름**으로 보낸 요청의 합계(`totals`), 시간대별 집계(`buckets`: 24시간은 1시간, 7·30일은 하루 단위), 최근 50건(`recent`)을 돌려준다. 하루와 시간의 경계는 `utc_offset_minutes`(분, 한국은 540)로 정하고, 기간은 지금이 속한 칸을 포함한다. 인증은 필요하지만 요청 한도는 쓰지 않고, `TRACE_API_ENABLED=false`이면 404이다.

| 값 | 계산 |
|---|---|
| 상태 | 입력 가드가 막으면 `blocked`, 모델이 답하면 `answered`, 그 밖(모든 모델 실패)은 `failed` |
| `small` / `frontier` | 답한 요청에서 **라우터가 고른** 경로 |
| `cost_usd` | 판정과 모든 모델 시도를 더한 값(`X-LLMOps-Cost-USD`와 같다) |
| `baseline_usd`, `saved_usd` | 요청 당시의 상용 단가로 기록한 값이 있는 요청만 비교한다(`compared`건, 그 요청들의 실제 비용은 `compared_cost_usd`) |
| `latency_ms` | 게이트웨이 단계의 시간 합(판정 시간은 라우터에 포함). p50·p95는 답한 요청만, nearest-rank |

`budget`은 설정된 상한마다 `period`(`day`/`month`), `limit_usd`, `spent_usd`, `resets_at`이고(없으면 빈 목록), 이것만은 **모든 키의 합**이며 `period` 질의와 무관하다.

본문, 입력 해시, 상류 오류 문구, 걸린 가드 규칙은 내보내지 않는다. 인증 실패(401), 형식 오류(422), 한도 초과(429)로 거절한 요청은 trace가 없어 집계에 없다. 읽을 때마다 기간의 첫 이벤트를 훑어 서버에서 더하며, 요청이 5,000건을 넘으면 최근 5,000건만 더하고 `truncated`가 `true`가 된다. 대량 트래픽용이 아니다.

## 응답 헤더

| 헤더 | 의미 |
|---|---|
| `X-Request-ID` | 이 요청의 trace 키 |
| `X-LLMOps-Route` | 라우터가 고른 경로(`small` / `frontier`) |
| `X-LLMOps-Fallback` | 다른 모델이 대신 답했는지(`true` / `false`). 답한 모델은 본문의 `model` |
| `X-LLMOps-Route-Reason` | 사유 범주(`judge_easy`, `promoted_low_confidence`, `keyword` 등) |
| `X-LLMOps-P-Easy` | 판정기가 낸 `p(easy)`(판정기를 거친 요청만) |
| `X-LLMOps-Cost-USD` | 이 요청의 비용(판정 호출 포함) |
| `X-LLMOps-Baseline-Cost-USD` | 같은 답을 상용 모델 단가로만 계산한 값. 상용 단가가 설정되지 않으면 생략. 둘의 차이가 아낀 금액(추정치) |
| `X-LLMOps-PII-Masked` | 모델에 보내기 전에 가린 값의 개수(가린 것이 없으면 생략) |
| `X-LLMOps-Output-Guard` | 출력 가드가 답에 한 일: `allow` / `mask` / `block`(꺼져 있으면 생략). `block`이면 본문이 비고 `finish_reason`이 `content_filter` |

## 장애 대체와 circuit breaker

고른 모델이 실패하면 다른 경로의 모델이 답하고, 모두 실패하면 502다. 이것만으로는 답이 없는 모델을 **요청마다** 시간 제한(`PROVIDER_TIMEOUT_S`, 기본 30초)까지 기다리게 되므로, 연속으로 실패한 모델은 잠시 뒤로 미룬다.

- 한 모델이 연속 `BREAKER_FAILURES`번(기본 5) 실패하면 `BREAKER_COOLDOWN_S`초(기본 30) 동안 **마지막 순서**로 돌린다. 그 뒤에는 요청 1건만 먼저 보내 보고, 성공하면 원래대로, 실패하면 다시 미룬다. `0`이면 끈다.
- 미룰 뿐 빼지 않는다. 다른 모델이 모두 실패하면 미룬 모델도 부르므로, 이 장치 때문에 실패하는 요청은 없다.
- 400·413·415·422는 요청의 문제로 보고 세지 않는다. 그렇지 않으면 거절당할 요청 몇 개로 다른 사용자의 경로를 바꿀 수 있다. 연결 실패, 시간 초과, 5xx, 401·403·404·429, 해석할 수 없는 답은 센다.
- trace에 `provider` / `skipped`(`reason: circuit_open`)가 남고, 대신 답한 요청은 지금처럼 `X-LLMOps-Fallback: true`다. 열리고 닫힐 때 로그를 남긴다.
- 네트워크를 거치는 라우팅 판정기(`jev`, `llm`)에도 적용한다. 열려 있으면 묻지 않고 규칙이 정한다(`judge` / `error`). **유해 답 판정에는 적용하지 않는다.** 건너뛰는 것은 검사를 건너뛰는 것이기 때문이다.
- 한계: 상태는 프로세스마다 따로다. 열리기 전에 보낸 요청은 끝까지 기다리고, 죽어 있는 동안에도 확인용 요청 1건은 시간 제한까지 기다린다. 일부만 실패하는 모델도 요청이 한꺼번에 몰리면 잠깐 열릴 수 있다(빠른 오류가 느린 성공보다 먼저 도착한다). 모델이 되살아나도 최대 `BREAKER_COOLDOWN_S`초는 다른 모델이 답한다(어려운 질문이 소형 모델로 갈 수 있다).
- 측정은 [부하 시험 기록](../../../docs/evals/2026-12-10_load-test.md).

## 스트리밍

`"stream": true`이면 OpenAI와 같은 SSE(`data: {chat.completion.chunk}` … `data: [DONE]`)로 답한다. `stream_options.include_usage`도 지원하고 응답 헤더는 비스트리밍과 같다. **답 전체를 만든 뒤에 보낸다**: 출력 가드가 답 전체를 봐야 하고(조각에 걸친 카드번호는 되돌릴 수 없다) 실패한 모델은 클라이언트에 닿기 전에 다른 모델로 바꿔야 하기 때문이다. 그래서 첫 토큰 지연은 줄지 않는다. 입력 차단(400)과 모든 모델 실패(502)는 스트림을 요청해도 JSON 오류이다. openai 파이썬 SDK로 mock 게이트웨이에서 확인했다.

### `STREAM_MODE=live` (선택)

모델이 쓰는 대로 전달한다. 출력 가드는 끝의 64자를 붙잡아 두고 그 앞만 검사해 내보내므로(조각에 걸친 값도 잡는다) 이어 붙인 결과는 한 번에 검사한 결과와 같다. 달라지는 점:

- 모델 교체는 **첫 조각이 오기 전**의 실패에만 한다. 그 뒤에 실패하면 이미 나간 글자는 두고 `error` 이벤트(`stream_interrupted`)와 `[DONE]`으로 끝낸다.
- 헤더가 답보다 먼저 나가므로 `X-LLMOps-Cost-USD`, `-Baseline-Cost-USD`, `-Output-Guard`가 없고 `X-LLMOps-Stream: live`가 붙는다. 비용과 가드 결과는 trace(`provider`·`output_guard` 이벤트, 스트림이 끝난 뒤 기록), 대시보드, 예산에 들어간다.
- 카나리가 나오면 그 자리에서 멈추고 `content_filter`로 끝낸다(카나리는 나가지 않는다). 클라이언트가 떠나면 trace에 `aborted`와 어림잡은 토큰이 남는다.
- 실제 모델에서 첫 글자가 짧은 답에서 23%, 긴 답에서 65% 빨라졌다(n=3, [값](../../../docs/evals/2026-12-10_latency-recheck.md)). 방식과 한계는 [기록](../../../docs/evals/2026-12-10_live-streaming.md).

## 문서 검색 (RAG, 선택)

`RAG_INDEX_PATH`에 색인 파일을 주면(`python -m rag.build`로 만든다) 질문에 가까운 문서 조각을 모델 호출 전에 붙인다. 기본은 꺼짐이다.

- **순서**: 입력 가드 → 개인정보 가림 → 라우팅(조각 없는 질문만 본다) → **검색** → 모델 호출. 검색어는 가린 마지막 사용자 메시지이고, 질문은 이 PC의 임베딩 모델(`uv sync --group train` 필요)로 벡터가 된다. 문서와 질문이 밖으로 나가지 않는다.
- **설정**: `RAG_TOP_K`(기본 3), `RAG_MIN_SCORE`(기본 0.814, 코사인 유사도 이상인 조각만). 임계값은 임베딩 모델과 문서 모음에 따라 달라서 바꾸면 다시 재야 한다.
- **붙는 모양**: 규칙은 system 메시지로 앞에 두고, 조각은 줄마다 `> `로 인용한 `<excerpt source=… section=…>`로 **마지막 사용자 메시지**에 질문과 함께 넣는다. 조각 안의 `</excerpt`는 바꿔 틀을 닫지 못하게 한다. 버퍼·live 스트리밍 모두 같다.
- **조각에 심은 지시**: 질문을 갈아치우는 지시는 막았지만, 문서의 규칙처럼 쓴 지시는 80% 따랐다. 색인에는 믿을 수 있는 문서만 넣어야 한다.
- **trace**: 단계 `retrieval`(`hit`/`miss`/`error`, 최고 유사도, 지연, 쓴 조각의 id와 점수). 조각의 글은 남기지 않는다. 클라이언트용 보기에는 조각 id와 점수만 나온다. 검색이 실패하면 조각 없이 답하고 `error`를 남긴다.
- 색인을 읽는 데 시작할 때 9초쯤(모델 로드), 질문당 검색 12 ms. Docker 이미지에는 `train` 그룹이 없어서 RAG를 켜려면 이미지에 넣어야 한다.
- 효과와 한계(찾는 비율, 범위 밖 질문에도 붙음, 토큰 약 36배)는 [기록](../../../docs/evals/2026-12-10_rag.md).

## 오류 형식

모든 오류 응답(401, 404, 405, 422, 500 포함)이 OpenAI와 같은 모양 `{"error": {"message", "type", "param", "code"}}` 하나이다. 그래서 OpenAI SDK의 예외 타입으로 그대로 올라온다. openai 파이썬 SDK 3.42.1로 확인했다: 401은 `AuthenticationError`, 요청 한도(429)는 `RateLimitError`, 입력 가드 차단(400)은 `BadRequestError`, 검증 오류(422)는 `UnprocessableEntityError`.

## 웹 화면 서빙

게이트웨이가 `code/frontend/dist`를 `/`로 서빙한다(`WEB_UI_ENABLED`, 기본 `true`). 빌드하지 않으면 `/`는 빌드 안내와 함께 503을 돌려준다. 화면의 동작은 [프런트엔드 문서](../../frontend/README.md)에 있다.

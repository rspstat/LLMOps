# 아키텍처 설계 노트

> 설계가 확정되는 대로 이 문서를 채운다.
>
> 코드 경로(`gateway/`, `evals/`, `tests/` 등)는 따로 적지 않으면 `code/backend/` 기준이다. 프런트엔드는 `code/frontend/`.

## 역할 분리

하나의 모델에 모든 것을 맡기지 않고, 일의 성격에 맞는 도구를 배치한다.

| 구성요소 | 맡는 역할 |
|---|---|
| 코드·규칙 | 정확한 계산, 정규식, 임계값 비교, 1차 필터 |
| Jev | 선택지가 정해진 판정(분류, yes/no + 확률, 점수) |
| 소형 오픈소스 모델 (Transformers / vLLM) | 쉬운 질의 응답, 직접 파인튜닝한 분류기·judge |
| 상용 API LLM | 어려운 추론, 긴 답변, 평가 기준(reference) 생성 |

Jev를 포함한 어떤 provider도 같은 인터페이스로 교체할 수 있게 설계하며, 같은 판정을 여러 방식으로 돌려 비교하는 것 자체가 평가 항목이다. 판정 provider(`DecisionProvider`)는 Jev, 로컬 파인튜닝 분류기(`classifiers/`), 대화 모델(`providers/llm_judge.py`), 오프라인 mock이 있다(`JUDGE_PROVIDER`).

## 1. 요청 흐름

> 구현된 흐름 기준. 스트리밍은 기본이 답을 다 만든 뒤 조각으로 보내는 호환 방식이고, `STREAM_MODE=live`이면 모델이 쓰는 대로 전달한다(출력 가드가 끝부분을 붙잡아 두고 검사). 판정기(Jev)는 `ROUTER_MODE=hybrid` 또는 `judge_only`일 때만 사용되고, 기본(`rules`)은 1단계와 같다.

`POST /v1/chat/completions` (Bearer 인증, `stream` 지원)

| 순서 | 단계 | 입력 → 출력 | 실패/차단 시 동작 |
|---|---|---|---|
| 0 | 요청 ID·인증 | Bearer 키 → 키 이름(401), 이름별 분당 한도(429, 선택). 서버가 `request_id` 생성, 응답 헤더 `X-Request-ID`로 반환. 클라이언트가 보낸 `X-Request-ID`는 안전한 값일 때만 `client_request_id`로 trace에 기록 | 항상 서버 생성 (trace 키 충돌·위조 방지) |
| 1 | 입력 가드 | 모든 메시지 본문 → `allow` / `mask` / `block` + 사유 + 점수. 개인정보는 자리 표시로 바꿔 다음 단계에 넘김(§4) | 400 `input_blocked`. 응답에는 범주만(`prompt_injection` 등), 세부 규칙은 trace에만 |
| 2 | 라우터 (+ 판정기) | 사용자 메시지 → `small` / `frontier` + 사유 + 신뢰도. 판정기를 불렀다면 `judge` 이벤트가 `router` 이벤트 바로 앞에 기록됨 | 규칙 hit이면 판정기를 부르지 않고 확정. 아니면 판정 → 임계값 승격(§3). 판정이 실패하면 규칙 결과로 대체하고 사유를 trace에 기록 |
| 3 | provider 호출 | 라우트에 매핑된 provider | `ProviderError`면 **다른 경로의 실제 모델**로 대체(소형→상용, 상용→소형)하고 시도마다 trace에 기록. 모두 실패하면 502 `provider_unavailable`. 응답 헤더 `X-LLMOps-Route` / `X-LLMOps-Fallback` / `X-LLMOps-Route-Reason` / `X-LLMOps-P-Easy` / `X-LLMOps-Cost-USD`(판정 + 모델 호출 합계) / `X-LLMOps-Baseline-Cost-USD`(같은 답을 상용 단가로만 계산한 값, 상용 단가가 없으면 생략)로 결정을 알림(사유는 `:` 앞 범주만, 비ASCII면 생략) |
| 4 | 출력 가드 | 답 → `allow` / `mask` / `block`. 그 뒤 자리 표시를 원래 값으로 복원(§4). `block`이면 200 + 빈 본문 + `finish_reason=content_filter`, 헤더 `X-LLMOps-Output-Guard` | 모델 비용은 그대로 발생 |
| 5 | trace 저장 | 요청 단위로 모아 한 트랜잭션으로 기록 | 저장 실패는 로그만 남기고 응답은 정상 반환 |

- `max_tokens`는 `MAX_OUTPUT_TOKENS`로 상한을 둔다. 요청의 `model` 필드는 받지만 라우터가 결정한다.
- 가드·라우터 임계값(최대 입력 길이, 긴 프롬프트 기준, 키워드, 단가)은 모두 설정(`gateway/settings.py`, 환경 변수)이며 코드에 하드코딩하지 않는다.
- 레이어 의존 방향: `gateway` → `guards` / `router` / `providers`. 하위 모듈은 `gateway`를 import하지 않고 자기 설정 객체만 받는다.

## 2. Provider 인터페이스

`providers/base.py`의 `Provider` 프로토콜: `name: str`, `async complete(ProviderRequest) -> ProviderResponse`.

- 요청: `messages`, `max_tokens`, `temperature`(선택). 응답: `content`, `model`, `prompt_tokens`, `completion_tokens`, `finish_reason`.
- 실패는 모두 `ProviderError`로 통일(네트워크, HTTP 오류, 잘못된 응답). 상세 오류 본문은 200자까지만 담고 키는 포함하지 않는다.
- 지연 시간은 호출하는 쪽(파이프라인)이 시도마다 잰다. provider가 직접 보고하지 않는다.
- 구현: `MockProvider`(결정적 echo, 장애 주입 가능), `OpenAICompatProvider`(vLLM·OpenAI 등 `/chat/completions` 호환 서버). Anthropic·Google 네이티브 API와 Jev는 같은 프로토콜로 이후 추가.
- `ProviderRegistry`: 라우트 이름 → provider. `failover_chain(route)`가 고른 provider → 다른 경로의 provider → (있다면) 명시적 최후 provider 순으로 돌려준다. 같은 객체는 한 번만. 운영 wiring은 최후 provider를 두지 않는다. 연속으로 실패한 provider는 파이프라인이 순서의 뒤로 돌린다(`providers/breaker.py`).
- 기본 provider는 mock이다. 실제 provider는 `SMALL_PROVIDER` / `FRONTIER_PROVIDER`를 명시적으로 바꿔야만 켜진다.

### 판정 provider (`providers/decision.py`)

글을 생성하지 않는 닫힌 선택지 판정(Jev의 역할)은 별도 프로토콜이다: `DecisionProvider.decide(state, ChoiceQuestion) -> ChoiceDecision`.

- 입력: `state`(판정 근거 전부. 정책 포함)와 `ChoiceQuestion`(질문 키, 지시문, `선택지 → 설명`). 출력: `choice`, 선택지별 `probabilities`, `confidence`, 모델명, 입력·출력 토큰.
- `validate_decision()`이 라우터에서 한 번 더 검증한다: 모르는 선택지·확률 범위(0~1) 밖·확률 합 1.05 초과는 `ProviderError`로 처리해 잘못된 판정기가 라우팅을 움직이지 못하게 한다.
- 구현: `MockDecisionProvider`(요청 길이만 보는 결정적 가짜, 장애 주입 가능, 기본값), `JevProvider`(`POST {JEV_BASE_URL}`에 `model` + `state` + `questions{키:{type:"choice", instructions, criteria}}`, 응답 `answers.<키>.{choice, probabilities, confidence}` + `usage`).
- `ClassifierDecisionProvider`(로컬 분류기. 정책 문구를 읽지 않고 요청 본문만 본다. 비용 0, 추론은 워커 스레드), `LLMJudgeProvider`(대화 모델에 JSON 판정을 요청. 확률은 모델의 자기 보고라 보정되지 않음. 비용은 그 모델의 단가). 판정기마다 임계값이 다르므로 `evals.run recommend`로 다시 고른다.
- **`JevProvider`는 서드파티 문서(LiteLLM, DigitalOcean)를 근거로 구현했고, 2026-10-13에 `api.typesafe.ai`로 실제 호출해 확인했다**(Bearer 인증, `state` + `questions` 요청, `answers.<키>.{choice, probabilities, confidence}`와 `usage` 응답이 모두 일치). 여전히 문서에 없는 것: `confidence`의 의미와 오류 응답 형식. 접근 경로(공식, Vercel AI Gateway, DigitalOcean)마다 URL·모델명이 달라 둘 다 설정이다.

## 3. 라우팅 정책

`ROUTER_MODE`로 세 가지 방식을 고른다.

| 모드 | 동작 | 용도 |
|---|---|---|
| `rules` (기본) | 규칙만. 길이 ≥ `ROUTER_LONG_PROMPT_CHARS` 또는 키워드 → `frontier`, 아니면 `small`(신뢰도 0.5). 판정기를 만들지도 않음 | 1단계 동작, 비용 0 |
| `hybrid` | 규칙이 `frontier`로 확정하면 그대로(판정기 호출 없음). 아니면 판정기에 easy/hard를 질의 | 운영 후보 |
| `judge_only` | 규칙 hit이어도 항상 판정기에 질의(규칙 결과는 `detail.rule_hint`에 기록) | 3단계에서 같은 트래픽으로 규칙 대 판정기를 비교 |

**승격 규칙 (단일 임계값)**: 판정기의 `choice == "easy"`이고 `p(easy) ≥ ROUTER_PROMOTE_THRESHOLD`(기본 0.51, 정책 v2a에서 보류 검증한 값: [결과](evals/2026-11-25_dataset-v2-holdout-results.md))일 때만 `small`. 그 외는 모두 `frontier`이며 사유로 구분한다.

| `reason` | 의미 |
|---|---|
| `judge_easy` | 확신 있는 easy → small |
| `judge_hard` | 판정기가 hard로 판정 → frontier |
| `promoted_low_confidence` | easy라고 했지만 확률이 임계값 미만 → 안전하게 frontier로 승격 |
| `judge_unavailable` | 판정기 실패(오류·타임아웃·잘못된 응답) → 규칙 결과를 그대로 사용 |
| `long_prompt`, `keyword:*`, `default_small` | 규칙 결과 |

- 판정 시 `router` 이벤트의 `confidence`는 `p(easy)`이다. 임계값 하나만 훑으면 되도록 이렇게 정했고, 3단계 평가에서 τ를 바꿔 가며 비용·정확도를 측정한다.
- 판정 정책(문구, 선택지 설명)은 `router/policy.py`에 있고 버전을 가진다 → [docs/prompts/router-policy.md](prompts/router-policy.md). 정책은 `state`에 포함되어 요청마다 판정기에 전달된다.
- 판정기가 실패하면 규칙 결과로 대체한다(안전하게 `frontier`로 보내는 대안은 비용 때문에 택하지 않았다). 오분류 위험이 있으므로 `judge_unavailable` 비율을 trace로 감시한다.
- 범위 밖: 응답을 받은 뒤 품질을 보고 상위 모델로 재시도하는 cascade는 하지 않는다(6단계 벤치마크 후보).

## 4. 가드레일

판정은 코드(규칙)로 한다. 요청은 모델에 닿기 전에, 답은 클라이언트에 닿기 전에 검사한다.

| 단계 | 대상 | 동작 | 설정 |
|---|---|---|---|
| 입력 | 빈 입력, 길이 초과 | 400 | `GUARD_MAX_INPUT_CHARS` |
| 입력 | 프롬프트 인젝션(영어·한국어 규칙, 기본 `v2`). 기본은 **사용자 메시지만** | 400 `input_blocked` | `GUARD_BLOCK_INJECTION`, `GUARD_INJECTION_RULES`, `GUARD_INJECTION_ROLES` |
| 입력 | (선택) 파인튜닝 분류기: 규칙을 통과한 요청을 한 번 더 검사 | 400 `input_blocked`. 분류기가 실패하면 규칙 결과를 따름 | `GUARD_CLASSIFIER_DIR`, `GUARD_CLASSIFIER_THRESHOLD` |
| 입력 | 개인정보·비밀키 | 가려서 통과(기본) / 400 / 통과 | `GUARD_PII_ACTION`, `GUARD_PII_KINDS` |
| 출력 | 카나리 문자열 | 답을 비우고 `finish_reason=content_filter` | `GUARD_OUTPUT_CANARIES` |
| 출력 | 모델이 만든 개인정보 | 가림(기본) / 답 전체 차단 / 통과 | `GUARD_OUTPUT_PII_ACTION` |

- **되돌릴 수 있는 마스킹**: 요청의 값은 `[EMAIL_1]` 같은 자리 표시로 바꿔 판정기와 모델에 보내고, 출력 가드를 지난 답에서 원래 값으로 되돌린다. 그래서 외부 모델에는 값이 가지 않으면서 클라이언트는 쓸 수 있는 답을 받는다. 출력 가드는 자리 표시 상태의 답을 보므로 새로 만들어진 개인정보만 잡는다.
- **trace에는 탐지한 값이 남지 않는다**: 해시와 (옵션) 본문은 항상 가린 글로 만든다. 종류별 개수만 기록한다.
- 탐지 한계(이름·주소 미탐지, 우회 표기, 오탐 조건)는 [guards 문서](../code/backend/guards/README.md)에 있다.
- **인젝션 방어율**: 처음 보는 표현(자체 보류)에서 규칙 `v2` 23.8%, 분류기 49.6%, 합쳐서 58.7%, 오탐 0/320. 공개 데이터 `jackhhao`에서는 95.7%였지만 학습 데이터와 같은 출처라 그대로 읽으면 안 된다. 가드는 한 겹의 방어이다. [기록](evals/2026-11-26_guard-v1.md).

## 5. Trace 스키마

요청 하나가 단계(guard / judge / router / provider)마다 한 행씩 `trace_events`에 쌓인다. 이후 단계의 이벤트(출력 가드, 평가 등)도 스키마 변경 없이 `stage` 값만 늘려 기록한다.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `request_id` | TEXT | 서버 생성 ID (= 응답 헤더 `X-Request-ID`). PK 일부 |
| `seq` | INTEGER | 요청 안에서의 순서(0부터). PK 일부 |
| `stage` | TEXT | `guard` / `judge` / `router` / `provider` / `output_guard` |
| `decision` | TEXT | guard·output_guard: `allow`·`mask`·`block`, judge: 선택지(`easy`·`hard`) 또는 `error`, router: 선택한 라우트, provider: `ok`·`error` |
| `confidence` | DOUBLE PRECISION | guard는 위험 점수(규칙은 0 또는 1), judge는 판정기의 `confidence`, router는 규칙 신뢰도 또는 판정 시 `p(easy)` |
| `model` | TEXT | 실제 응답한 모델 (judge·provider 단계) |
| `prompt_tokens`, `completion_tokens` | INTEGER | judge에서는 입력·출력 토큰. 서버가 `usage`를 주지 않으면 추정값 |
| `cost_usd` | DOUBLE PRECISION | 토큰 × 단가(설정; 라우트별, 판정기는 `JEV_PRICE_*`). 대신 답한 모델은 그 모델 라우트의 단가로 계산. mock은 단가를 0으로 둔 경우 0 |
| `latency_ms` | INTEGER | 단계별 소요 시간. `router`의 값은 판정기 호출을 포함한 라우팅 전체 |
| `detail_json` | TEXT | 사유, provider 이름, fallback 여부, 오류 요약, `client_request_id`, 입력 길이·해시, 판정 시 `probabilities`·`policy_version`·`threshold`·`p_easy`·`rule_hint`, 답한 `provider` 이벤트의 `baseline_cost_usd`(상용 단가가 설정된 경우) 등 |
| `created_at` | TEXT | ISO-8601 UTC, 마이크로초까지 폭 고정 |

- 이식성: `AUTOINCREMENT` 같은 방언 기능 없이 복합 PK만 쓰고, 타입은 TEXT / INTEGER / DOUBLE PRECISION으로 제한했다. PostgreSQL에서도 이 타입 그대로 쓴다. 시간 조회는 폭이 고정된 UTC 문자열의 비교로 하고, `seq = 0` 행의 `created_at`에만 부분 인덱스를 둔다. JSON 검색이나 복잡한 시간 질의가 필요해지면 `detail_json` → JSONB, `created_at` → TIMESTAMPTZ로 바꾼다.
- 저장소 선택: `DATABASE_URL`을 `create_trace_store()`가 해석한다. `sqlite:///경로`(기본) 또는 `postgresql://…`(`gateway/trace_postgres.py`, 선택 의존성 `postgres`). 두 저장소는 같은 테이블이고 같은 계약 테스트를 통과한다. PostgreSQL 저장소는 호출마다 연결을 열며(풀 없음) URL은 비밀번호 때문에 `SecretStr`이다. `TraceStore` 프로토콜은 `write_many(events)`(한 트랜잭션), `get(request_id)`(`seq` 순), `requests_since(client, since, limit)`(그 키의 최신 요청), `cost_since(since)`(모든 키의 비용 합, 예산 검사용이며 비용이 있는 행의 부분 인덱스로 답함)이다.
- 개인정보: 프롬프트 본문은 기본적으로 저장하지 않는다(`input_chars`, `input_sha256` 앞 16자만). `TRACE_STORE_CONTENT=true`일 때만 `detail.input`에 저장한다. 레포가 Public이므로 DB 파일은 커밋하지 않는다(`*.sqlite3`는 `.gitignore`).
- 조회: 요청한 키는 `GET /v1/traces/{request_id}`로 자기 요청의 단계를 읽는다(2026-11-26부터). 첫 이벤트에 기록한 키 이름으로 소유를 확인하고, 본문·상류 오류·가드 규칙 이름·분류기 점수는 내보내지 않는다(`gateway/trace_view.py`). `GET /v1/dashboard`(2026-11-28부터)는 같은 소유 규칙으로 기간의 합계와 최근 요청을 계산한다(`gateway/dashboard.py`, 계산 방법은 [gateway 문서](../code/backend/gateway/README.md)). 그 밖의 확인은 `TraceStore.get()`으로 한다.

## 6. 평가 설계

> 3단계(구현됨): `evals/`. 도구는 mock으로 검증했고, **2026-10-13에 Qwen + Jev로 첫 실측을 했다** → [결과](evals/2026-10-13_qwen-first-run.md). 표본(n=80)이 작고 라벨이 검토 전이라 관찰로 읽는다.

**질문**: 어떤 라우팅 설정(모드 × 임계값 τ)이 비용을 얼마나 줄이고 정확도를 얼마나 잃는가?

### 수집(collect)과 재생(replay)의 분리

설정을 바꿀 때마다 모델을 다시 부르면 τ를 훑는 것만으로 비용이 곱해진다. 그래서 둘로 나눈다.

1. `collect` (`evals/collect.py`): 항목마다 **판정기 1회, 소형 모델 1회, 상용 모델 1회**를 순서대로 호출해 응답·토큰·지연·비용·판정 확률을 `evals/cache/<이름>.jsonl`에 쌓는다(항목마다 즉시 기록, 중단 후 이어서 실행 가능). 실호출은 여기서만 일어난다.
2. `report` (`evals/replay.py` → `report.py`): 캐시만 읽어서 설정 조합마다 "그 설정이면 어느 경로로 갔을지"를 계산하고, 그 경로의 캐시된 응답을 채점·집계한다. 호출 0회, 결정적, τ 스윕이 공짜다.

- 재생은 라우팅을 다시 구현하지 않는다. 게이트웨이의 `RuleRouter` / `HybridRouter`를 **녹화된 판정을 돌려주는 `DecisionProvider`**와 함께 그대로 실행한다. 테스트가 "실제 데이터셋을 mock으로 수집·재생한 라우팅 = 라우터를 직접 호출한 라우팅"을 모든 τ에서 확인한다.
- 판정기를 부른 항목에만 판정 비용·지연이 더해진다(규칙 hit이면 0). 판정 실패는 기록된 그대로 재현되어 규칙 결과로 대체된다.
- 근사: 파이프라인을 거치지 않고, 항목당 모델 응답·지연은 한 번 측정한 값이다.

### 캐시 무효화

캐시 키 = 프롬프트 해시 + 소형·상용·판정기 identity(모델명, 상용은 엔드포인트 포함) + 정책 버전 + `max_tokens`. 하나라도 바뀌면 그 항목은 다시 수집된다. 리포트는 메타데이터와 키가 일치하는 기록만 사용하고 나머지는 "stale"로 제외·표시한다(일부만 다시 수집해 서로 다른 모델의 결과가 한 설정으로 섞이는 것을 막기 위함).

### 비용 안전장치

기본은 mock. mock이 아닌 provider로 `collect` 하려면 셸의 `ALLOW_LIVE_CALLS=1`과 `--budget-usd`가 모두 필요하다(`--dry-run`은 호출 없이 예상 호출 수·토큰·비용 상한만 출력). 예산은 새 항목을 시작하기 전에 실제 누적 비용으로 검사한다. 실패한 호출은 기록되고 실행은 계속되며, 해당 항목은 리포트에서 제외된다.

### 데이터셋과 채점

- `evals/datasets/routing_v1.jsonl`: 영어·한국어 각 40개, 5개 범주(사실·변환·수학·분류·추론). **AI가 작성했고 난이도 라벨은 검토 전**이다(`labels_reviewed=false`, 리포트에 경고). 자세한 구성과 한계는 `evals/datasets/README.md`.
- `routing_v2_dev.jsonl`(600) + `routing_v2_holdout.jsonl`(400, 동결): 정확도 95%를 보장할 수 있는 크기를 목표로 만든 데이터. 절반은 직접 작성, 절반은 정답을 코드가 계산하는 생성기이고 id에 출처가 있다. [구성과 사전 등록](evals/2026-11-25_dataset-v2.md), 측정 결과는 [개발용](evals/2026-11-25_dataset-v2-dev-results.md)과 [보류 검증](evals/2026-11-25_dataset-v2-holdout-results.md). 보류는 한 번 측정해 소진됐다(`consumed`).
- 규칙 채점만 사용한다(`exact` / `number` / `choice` / `contains`). 긴 생성·창작 같은 `open` 항목과 그 채점에 쓰는 LLM-as-judge는 없다(라우팅 판정기로 대화 모델을 쓰는 비교는 [했다](evals/2026-11-26_llm-judge.md)).
- 채점 구멍을 mock 응답으로 찾아 고쳤다: 프롬프트를 따라 말하기만 해도 정답이던 14문항, 선택지를 나열하는 얼버무림 답. `choice` + `options` + 얼버무림 규칙으로 막았고 테스트로 고정했다 → [트러블슈팅](troubleshooting/2026-10-13_채점-에코-통과.md).

### 지표 (`evals/metrics.py`)

| 지표 | 정의 |
|---|---|
| 정확도 | 채점 가능한 문항의 정답률 + Wilson 95% 구간 |
| 비용 / 절감률 | 1k 요청당 비용(판정 비용 포함), `all_frontier` 대비 절감률과 정확도 변화 |
| 지연 | p50 / p95 (판정 지연 포함, nearest-rank) |
| 라우팅 | 상용 비율, 판정 호출률·실패율, 승격률, 낭비(easy→frontier)·위험(hard→small) 수 |
| 판정기 품질 | `p(easy) ≥ τ`를 "easy" 예측으로 본 정밀도·재현율. 기준 라벨 2종: 작성자 라벨, 실측(소형 모델이 실제로 맞힘) |
| 모델 단독 정확도 | 난이도 라벨·범주·언어별 소형/상용 정확도 (작성자 라벨이 현실과 맞는지 점검) |

### 임계값 추천 (`evals/recommend.py`)

목표 정확도를 주면 그것을 통계적으로 보장할 수 있는 가장 싼 τ를 고른다. 규칙은 코드 문서에 결과를 보기 전에 고정했다.

- **후보**: 판정기가 `easy`로 낸 p(easy) 값 전부. 라우터가 `easy`이고 p(easy) ≥ τ일 때만 소형 모델로 보내므로 결정은 그 값에서만 바뀐다.
- **합격**: 정확도의 단측 95% Wilson 하한(`metrics.wilson_interval`, z는 표준 라이브러리 `NormalDist`)이 목표 이상. 점추정이 아니라 하한을 쓰는 이유는 표본이 작을 때 실제 정확도가 훨씬 낮을 수 있어서이다.
- **선택**: 합격 중 비용 최저, 동률이면 더 큰 τ(같은 결과를 내는 구간의 높은 끝이라 가장 보수적).
- **합격이 없을 때**: 정확도가 목표를 **넘는** 가장 싼 후보에 대해 하한이 목표에 닿는 데 필요한 항목 수를 계산한다(정확도가 목표와 같거나 낮으면 항목을 늘려도 소용이 없으므로 제외).
- **선정과 검증 분리**: 고른 τ를 고르는 데 쓰지 않은 캐시에서 다시 재고 보장은 그쪽을 따른다. 정책 버전이 다른 캐시와 mock 캐시는 거부한다. 검증 데이터가 `consumed`이면 경고한다.
- 입력은 캐시뿐이라 호출 비용이 없다. 종료 코드 3은 "보장할 수 있는 τ 없음 또는 검증 불합격"이다.

### 비교 설정

`all_small`, `all_frontier`(상·하한), `rules`, `hybrid@τ`, `judge_only@τ` (τ = 0.5~0.9, 기본). 규칙 hit 프롬프트를 일부러 섞어 `rules`가 `all_small`과 같아지지 않게 했다(오탐 포함).

### 실행

`uv run python -m evals.run validate | collect | report` (옵션은 CLAUDE.md 명령어 참고). 산출물: `evals/reports/<이름>/{report.md, configs.csv, judge_quality.csv, summary.json}` (`.gitignore` 대상 — 의미 있는 결과는 `docs/`로 복사해 커밋).

### 아직 하지 않은 것

- 다른 제공사 모델(GPT-6 계열 등)로 같은 평가를 수집해 비교. 지금은 Qwen 한 계열뿐이다.
- 판정 정책 v2(v1은 80문항 전부 easy로 판정)와 보류 데이터 검증. 임계값을 평가 데이터에서 골랐으므로 낙관적이다.
- 난이도 라벨 검토. 표본 확대(n=80은 신뢰구간이 넓다).
- 항목당 반복 측정, LLM-as-judge, 긴 생성 품질 측정.

## 7. 결정 기록

| 날짜 | 결정 | 이유 |
|---|---|---|
| 2026-10-12 | 저장소 이름 `LLMOps`, Public 생성 | |
| 2026-10-13 | trace 저장소는 SQLite로 시작. `TraceStore` 인터페이스와 `DATABASE_URL`로 선택하고, 이식 가능한 컬럼 타입만 사용. 평가(3단계) 전 PostgreSQL로 교체 | 환경에 PostgreSQL이 없고 1단계 목표가 끝까지 동작하는 관통이므로. 평가 단계에서 집계 쿼리가 필요해지는 시점에 이행 |
| 2026-10-13 | `openai_compat` provider를 1단계에 포함. 테스트는 mock HTTP만, 실호출은 `ALLOW_LIVE_CALLS=1`로 켜는 수동 스모크 스크립트(`scripts/smoke_live.py`)로 분리 | 실제 모델 호출 경로는 검증하되 비용과 키 노출을 통제하기 위해 |
| 2026-10-13 | `/v1/traces` 조회 엔드포인트는 두지 않음. 응답 헤더에 `X-Request-ID`, 저장소에 `get(request_id)` 제공 | 인증과 노출 범위 문제를 피하고 1단계 범위를 지키기 위해 |
| 2026-10-13 | Python 3.12를 uv로 고정 (`.python-version`, `requires-python >=3.11`, `uv.lock` 커밋) | 재현 가능한 환경, 시스템 Python 혼재(msys64/3.14) 회피 |
| 2026-10-13 | 기본 provider는 mock, trace에 프롬프트 본문은 기본 미저장(길이·해시만) | 실수로 인한 과금 방지, Public 레포와 개인정보 보호 |
| 2026-10-13 | 요청 ID는 항상 서버가 생성하고, 클라이언트의 `X-Request-ID`는 안전한 값만 `client_request_id`로 trace에 기록 | trace PK가 요청 ID라서, 클라이언트 값을 그대로 쓰면 재사용 시 저장 실패·타 요청 trace 오염이 가능. 구현 중 발견해 계획(수용/생성)에서 변경 |
| 2026-10-13 | ~~provider 장애 시 항상 오프라인 mock fallback으로 응답~~ → 아래 "fallback을 다른 경로의 실제 모델로 변경" 행으로 대체됨 | 당시 근거: Jev·외부 API 장애에도 시스템이 동작해야 한다는 원칙. 실가동에서 틀린 선택으로 확인 |
| 2026-10-13 | 입력 가드·라우터는 1단계에서 규칙(정규식, 길이, 키워드)만 사용 | 한 줄 관통이 목표. 정확도는 한계가 있고(오탐·미탐 존재) 4단계(가드 고도화)와 2단계(Jev 라우팅)에서 개선·측정 |
| 2026-10-13 | 승격 규칙은 단일 임계값: 판정기가 easy이고 `p(easy) ≥ ROUTER_PROMOTE_THRESHOLD`(0.7)일 때만 소형 모델, 그 외는 상용 모델 | 3단계 평가에서 조정할 값이 τ 하나라 비용·정확도 곡선을 단순하게 훑을 수 있음. 불확실하면 비싼 쪽으로 가는 보수적 방향 |
| 2026-10-13 | 판정기 실패 시 규칙 결과로 대체하고 `judge_unavailable`로 기록 (안전하게 frontier로 보내지 않음) | 판정기 장애가 곧 비용 급증이 되지 않게 함. 대신 오분류 위험이 있어 발생 비율을 trace로 감시 |
| 2026-10-13 | `ROUTER_MODE=judge_only` 포함 (규칙 단락 없이 항상 판정기에 질의) | 3단계·6단계에서 같은 트래픽으로 규칙 대 Jev를 비교하려면 필요. 코드는 몇 줄 |
| 2026-10-13 | 판정용 `DecisionProvider`를 생성용 `Provider`와 별도 프로토콜로 분리 | Jev는 `messages`를 받아 글을 쓰는 모델이 아니라 `state`+`questions` → 선택지·확률을 돌려주는 API이고, 역할 분리 원칙(Jev는 판정만)을 타입으로 강제 |
| 2026-10-13 | 기본값은 `ROUTER_MODE=rules`, `JUDGE_PROVIDER=mock`. `JevProvider`는 서드파티 문서 기반이며 실호출 미검증 | Jev 접근 권한 여부 불명, 실수로 인한 호출 방지. 접근이 승인되면 `scripts/smoke_live.py --target jev`로 1회 확인 후 이 행을 갱신 |
| 2026-10-13 | 판정 정책을 `state`에 포함하고 `POLICY_VERSION`을 모든 `judge` 이벤트에 기록 (`docs/prompts/router-policy.md`) | CLAUDE.md 원칙(판단 근거 정책은 입력에 포함)과 평가 재현성 |
| 2026-10-13 | Docker는 0~2단계에서 사용하지 않음. PostgreSQL·Qdrant 도입 시점(3단계 전후)에 docker compose 도입을 다시 검토 | 지금은 SQLite·mock으로 충분하고 로컬에 Docker가 없음. vLLM은 Windows 네이티브가 안 되어 WSL2 또는 Docker가 필요하며 GPU 사양 확인 후 결정 |
| 2026-10-13 | **정정**: 3단계 평가는 SQLite를 유지한다. PostgreSQL 교체 시점은 "평가 전"(위 첫 결정)에서 "대량 누적·동시 접근이 필요해질 때"로 바꾼다 | 평가 v1은 캐시 JSONL과 메모리 집계(수백 행)로 충분하다고 설계 과정에서 확인. Docker·PostgreSQL을 먼저 들이면 평가 도구보다 환경 작업이 앞선다 |
| 2026-10-13 | 평가를 `collect`(실호출, 항목당 판정기+소형+상용 각 1회, 캐시)와 `report`(캐시 재생)로 분리 | τ·모드를 바꿀 때마다 모델을 다시 부르면 비용이 곱해지고 결과가 비결정적이 됨. 캐시 재생이면 스윕이 공짜이고 재현 가능 |
| 2026-10-13 | 재생은 게이트웨이의 실제 `HybridRouter`를 녹화된 판정기와 함께 실행 (라우팅 로직 재구현 금지) | 평가 로직과 운영 로직이 갈라지면 평가가 운영을 대표하지 못함. 테스트로 동치 확인 |
| 2026-10-13 | 평가 데이터셋 `routing_v1`은 AI가 작성한 80개(한·영 각 40), 난이도 라벨은 검토 전(`labels_reviewed=false`)이며 리포트에 경고 표시 | 외부 데이터·학교 자료 없이 공개 가능. 라벨 주관성 때문에 사람 검토가 필요하고, 검토 전임을 숨기지 않기 위해 |
| 2026-10-13 | 3단계 채점은 규칙 기반만 사용 (`exact`/`number`/`choice`/`contains`). LLM-as-judge는 6단계로 연기 | 규칙 채점은 비용 0·결정적. LLM judge는 비용과 편향 검증이 필요해 Jev vs 분류기 vs LLM judge 비교(6단계)에서 다룸 |
| 2026-10-13 | 판정기를 두 라벨로 평가: 작성자 난이도 라벨, 실측(소형 모델이 실제로 맞힘) | 작성자 라벨은 가설이라 실제 소형 모델 정답과 대조해야 함 |
| 2026-10-13 | 채점기에 `choice` 문항의 `options`와 얼버무림 규칙(첫 세 단어에 선택지 둘 이상 → 오답) 추가, 프롬프트 반복이 정답이 되는 문항 제거 | mock 응답(프롬프트 echo)이 16.2%를 받는 것을 보고 발견. 선택지 나열 답이 정답으로 채점되면 소형 모델의 정확도가 부풀려져 라우팅이 좋아 보임 |
| 2026-10-13 | 실측 구성: 소형 모델은 호스팅 OpenAI 호환 API의 저가 채팅 모델, 상용 모델은 OpenAI 호환 API, 판정기는 Jev (사용자 선택). 이를 위해 `SLM_API_KEY`를 추가하고, 키가 있으면 과금 대상으로 본다 | 기존 `slm` 경로는 키 없는 자체 서빙 서버(vLLM·Ollama)만 가정했음. 호스팅 API는 인증이 필요 |
| 2026-10-13 | 과금되는 모델(상용, Jev, 키가 있는 소형)에 단가가 없으면 실호출 `collect`를 거부하고 dry-run에서는 경고 | 예산 가드는 단가×토큰의 합이라 단가 0이면 영원히 발동하지 않음. 가드가 있다고 믿고 과금되는 상황을 막기 위해 |
| 2026-10-13 | OpenAI 호환 어댑터는 400 본문이 `max_completion_tokens` / `temperature`를 지목할 때만 그 파라미터를 바꿔 최대 두 번 다시 보내고 이후 호출에 기억. 그 외 오류는 재시도 없음 | 일부 최신 호스팅 모델이 `max_tokens`나 `temperature=0`을 거부한다는 사전 지식에 근거한 방어. 과금되지 않는 파라미터 오류에 한정. **실제 API로 확인하지 못했고 mock HTTP로만 검증** |
| 2026-10-13 | 토큰 한도에 걸려 `content`가 null인 응답은 오류가 아니라 빈 답으로 기록하고, 수집 중과 리포트에서 "빈 응답"을 경고 | 추론 모델은 `max_tokens`를 숨은 추론에 다 써서 답이 비는데, 이는 오답으로 채점되어 모델이 실제보다 약해 보이게 만듦 |
| 2026-10-13 | `Settings`에 `hide_input_in_errors=True`를 설정하고 `evals.run check`(값 없이 .env 상태를 설명)를 추가 | 설정 검증 오류가 `.env`의 API 키 원문을 그대로 출력하는 것을 테스트로 발견. 증상이 보인 CLI가 아니라 원인인 설정 클래스에서 막아 서버 시작·스모크까지 한 번에 차단 → [트러블슈팅](troubleshooting/2026-10-13_설정-오류에-키-노출.md). 키를 채웠는데 provider가 mock이라 아무 일도 안 일어나는 혼란을 줄이기 위해 `check`도 추가 |
| 2026-10-13 | 모델 전용 추가 요청 필드를 `SLM_EXTRA_BODY` / `FRONTIER_EXTRA_BODY`(JSON)로 보낼 수 있게 함. 어댑터 고유 필드(model, messages, max_tokens, temperature 등)는 덮어쓸 수 없고, 캐시 키(모델 identity)에 해시로 포함 | Qwen 최신 모델(3.7-flash, 3.8-max 등)은 추론이 기본으로 켜져 있어 `max_tokens=64`에서 빈 답이 남. 끄려면 `enable_thinking:false`가 필요한데 OpenAI 프로토콜에 자리가 없음. 같은 방식이 다른 제공사(Gemini thinking 설정 등)에도 필요. 추론 모드를 바꾸면 답이 달라지므로 캐시를 공유하면 안 됨 |
| 2026-10-13 | `JevProvider` 실호출 검증 완료: 요청·응답 형식이 서드파티 문서와 일치. 기본값(`rules` + `mock`)은 유지 | 2026-10-13 `scripts/smoke_live.py --target jev` 1회와 80문항 수집에서 확인(`jev-1.13.0`). `confidence`의 의미는 여전히 문서화되지 않음. 위 "미검증" 행을 대체 |
| 2026-10-13 | 기본 임계값 스윕을 0.5~0.995로 상단을 촘촘히 변경 (`0.5,0.7,0.9,0.95,0.97,0.98,0.99,0.995`) | 첫 실측에서 Jev 확률이 포화(최소 0.94, 중앙값 1.0, 80/80 easy)해 0.5~0.9 구간이 구분력이 없었음. 쓸 만한 구간이 0.99 근처 |
| 2026-10-13 | 리포트에 찍는 모델 식별자에서 엔드포인트의 계정·워크스페이스 ID 라벨을 가림 (`display_identity`). 캐시 키는 실제 URL을 유지 | 첫 실측 리포트에 Alibaba 워크스페이스 ID가 그대로 들어갔고, 리포트는 docs/로 복사해 커밋하도록 안내돼 있어 공개 저장소로 샐 수 있었음 |
| 2026-10-13 | 첫 실측 해석: 정책 v1의 Jev는 `hard`를 한 번도 내지 않았지만(80/80 easy) 순위 신호는 있음(AUC 0.935). τ≈0.995에서 `all_frontier`와 같은 정확도(97.5%)에 비용 47% 절감. **임계값을 같은 데이터에서 골랐으므로 낙관적** | [상세](evals/2026-10-13_qwen-first-run.md). 다음은 정책 v2와 보류 데이터 검증 |
| 2026-10-13 | 게이트웨이 서버를 실제 Qwen + Jev로 처음 가동해 확인(`hybrid`, τ=0.995, 임시 인증 키, 별도 SQLite). 정상·차단·인증·fallback 시나리오가 의도대로 동작. 열린 문제 4건: fallback이 의미 없는 echo를 200으로 반환, 401·422 오류 본문이 OpenAI 형식이 아님, 기본 임계값 0.7이 Jev와 맞지 않음, 응답에 경로·판정이 드러나지 않음 | [상세](evals/2026-10-13_gateway-live-run.md). 각 항목은 설계 결정이 필요해 아직 고치지 않음 |
| 2026-10-13 | fallback을 **다른 경로의 실제 모델로 변경**: 소형이 실패하면 상용, 상용이 실패하면 소형이 답하고 모두 실패하면 502. mock 대체 응답은 운영 wiring에서 제거(mock은 mock 모드의 provider로만 존재). 응답 헤더 `X-LLMOps-Route`·`X-LLMOps-Fallback`·`X-LLMOps-Route-Reason`·`X-LLMOps-P-Easy` 추가. 대체 모델의 토큰은 그 모델의 단가로 계산 | 실가동에서 소형 키 오류 시 "질문을 따라 말하는 문장"이 HTTP 200으로 나가 장애가 묻힘(열린 문제 1·4). 품질이 다른 모델로 대체될 수 있으므로 헤더·`model`·trace로 항상 드러냄. 상용→소형 대체는 품질이 낮아질 수 있어 `X-LLMOps-Fallback: true`로 구분. CLAUDE.md의 "mock/오픈소스 fallback을 항상 유지" 원칙과 달라지는 점은 문구 수정 제안으로 사용자에게 올림 |
| 2026-10-13 | 모든 오류 응답을 OpenAI 형식 `{"error": {message, type, param, code}}`로 통일(`gateway/errors.py`): 401은 `invalid_api_key`, 검증 오류는 `invalid_request`(+`param`에 필드 경로), 404·405·500도 포함. 상태 코드는 유지(422는 400으로 바꾸지 않음). 검증 오류는 입력 값을 응답에 담지 않음 | 실가동에서 가드·스트리밍 거절은 `error` 형식인데 인증·검증 실패는 FastAPI 기본 `detail`이라 OpenAI SDK 클라이언트가 오류를 일관되게 읽지 못했음(열린 문제 2). 400 대신 422를 유지한 이유: 상태 코드 변경은 기존 계약을 바꾸는 일이고, 이번 문제는 본문 모양이었음. OpenAI 파이썬 SDK 3.42.1로 확인함(2026-11-03): 401은 `AuthenticationError`, 입력 가드 차단 400은 `BadRequestError`, 검증 오류 422는 `UnprocessableEntityError`로 올라오고 본문(`code`, `param`)이 그대로 보임 |
| 2026-10-13 | 리포트는 mock인 구성 요소를 구분해 표시: 판정기만 mock이면 소형·상용·`rules` 수치는 유효, `hybrid`·판정기 품질만 무효 | Jev 접근 전에도 모델 수치를 먼저 얻을 수 있으므로, 유효한 수치까지 일괄 폐기하게 만들지 않기 위해 |
| 2026-10-13 | 실호출 `collect`는 `ALLOW_LIVE_CALLS=1` + `--budget-usd` 필수, 캐시 키에 모델 identity·정책 버전·`max_tokens` 포함, 리포트는 메타와 키가 맞는 기록만 사용 | 비용 사고 방지, 모델을 바꿔 일부만 다시 수집했을 때 결과가 섞이는 것을 방지 |
| 2026-10-13 | 저장소를 `code/backend`(Python 전부: gateway·providers·router·guards·evals·scripts·tests·pyproject·uv.lock·`.env`)와 `code/frontend`(React)로 분리하고, 문서(`docs/`)·README·CLAUDE.md는 루트에 둠. 파일은 `git mv`로 옮겨 이력을 유지하고, 비어 있던 자리표시 폴더는 삭제 | 웹 화면(React)을 추가하면서 백엔드·프런트엔드 도구 체인(uv, npm)이 섞이지 않게 하기 위함. 이동 전후로 테스트 596개·린트 결과가 같음을 확인. 함께 고친 것: `.gitignore`의 평가 캐시·리포트 경로(루트 기준이라 옮기면 커밋 대상이 될 뻔함), 실행 위치가 `code/backend`로 바뀌어 `.env`와 `data/`도 그 아래로 이동 |
| 2026-10-13 | 최소 웹 화면을 **React + Vite + TypeScript**(`code/frontend`)로 만들고, 빌드 결과(`dist`)를 게이트웨이가 직접 서빙(같은 출처라 CORS 불필요, 서버 하나; 처음에는 `/demo`, 2026-10-21에 `/`로 변경). `WEB_UI_ENABLED`(처음 이름은 `DEMO_UI_ENABLED`, 기본 켜짐)로 끌 수 있고, 빌드가 없으면 화면 주소는 안내와 함께 503. 로드맵 7단계(대시보드)의 일부를 앞당긴 것 | "웹 서비스"로 보이는 결과물이 필요하고, 응답 헤더로 노출한 라우팅 결정을 눈으로 보여 주기 위함. 정적 HTML 한 장 대신 React를 택한 이유: 이후 대시보드·평가 리포트 화면을 붙일 구조가 필요하고 Node 환경이 이미 있었음 |
| 2026-10-13 | 웹 화면의 보안 규칙: 게이트웨이 키는 React 상태에만 두고 저장소·URL에 남기지 않음, 모델 출력과 오류 메시지는 텍스트로만 렌더링(`dangerouslySetInnerHTML` 미사용), 화면 응답에 엄격한 CSP(`default-src 'self'`, 인라인 스크립트·스타일 금지)·`nosniff`·`frame-ancestors 'none'`. 화면 페이지 자체는 비밀이 없어 인증 없이 열리고 API 호출은 여전히 Bearer 키 필요 | 모델 출력은 신뢰할 수 없는 텍스트이고 키가 브라우저에 입력됨. `<img onerror>`가 든 질문을 헤드리스 브라우저로 실제로 보내 `<img>` 요소가 생기지 않음을 확인 |
| 2026-10-13 | 프런트엔드 의존성 추가: `react`·`react-dom`(화면), `vite`·`@vitejs/plugin-react`(개발 서버·빌드), `typescript`·`@types/react`·`@types/react-dom`(타입 검사), `vitest`(API 클라이언트·요약 로직 단위 테스트). `package-lock.json` 커밋, `node_modules/`·`dist/`는 무시 | 새 의존성은 이유를 남기는 규칙. 컴포넌트 렌더링 테스트용 라이브러리(jsdom, Testing Library)는 추가하지 않고, 렌더링은 헤드리스 브라우저로 직접 확인 |
| 2026-10-13 | 응답 헤더 `X-LLMOps-Cost-USD` 추가(해당 요청의 trace 이벤트 `cost_usd` 합계: 판정 호출 + 모든 provider 시도) | 웹 화면이 "비용 차이가 보인다"를 보여 주려면 응답에 비용이 있어야 함. trace 조회 API 없이 해결 |
| 2026-10-13 | 웹 화면을 실제 Qwen + Jev 서버에 헤드리스 브라우저로 연결해 확인하고, 수정한 fallback도 실제 장애(소형 키 오류)로 재현. 총 비용 약 $0.0007 | 첫 실가동에서 틀린 것으로 드러난 fallback 설계가 수정 후 실제 모델에서 의도대로 동작하는지, 화면의 값이 trace와 같은지를 확인하기 위함. [상세](evals/2026-10-13_gateway-live-run.md) |
| 2026-10-19 | 판정 정책을 버전 객체(`Policy`, `router/policy.py`)로 바꿔 `ROUTER_POLICY`로 선택하고 `evals.run collect --policy`로 평가. 게시된 문구는 해시로 고정(고치면 새 버전), 정책 버전은 평가 캐시 키·trace에 포함 | 정책 문구가 라우팅을 바꾸므로 측정과 문구가 항상 짝지어져야 하고, 버전이 섞인 캐시가 재사용되면 결과가 거짓이 됨. 10/13 캐시는 그대로 유효(드라이런으로 확인) |
| 2026-10-19 | 정책 v2 검증 방식: 후보(v2a, v2b)와 선택·채택 규칙을 측정 전에 문서로 등록하고, 개발용 80문항에서 후보를 고른 뒤 **동결한 보류 60문항에서 한 번만** v1과 비교. 결과: 규칙 6으로는 v2a **미채택**(비용 조건 실패). 다만 v1의 개발용 τ는 보류에서 일반화 실패(96.25% → 90.0%), v2a는 확률이 퍼지고 기본 τ 0.7이 보류에서도 100%·절감 35.7%. 기본 정책 변경은 사용자 결정 대기 | 같은 데이터에서 문구와 τ를 고르면 낙관적이라는 10/13의 우려를 보류 데이터로 확인. 규칙 6이 정확도를 맞추지 않은 비용 비교라는 허점이 있었고 결과를 바꾸지 않은 채 기록함. [상세](evals/2026-10-19_policy-v2.md), [문구와 규칙](prompts/router-policy.md) |
| 2026-10-19 | 웹 화면 디자인 개편: 라이트/다크 테마를 CSS 변수로 구성(OS 설정을 따르고 토글로 덮어쓰며 선택은 `localStorage`에 테마 이름만 저장), 애니메이션은 CSS 키프레임과 작은 훅(`requestAnimationFrame`)으로만 구현, 요청이 지나간 단계를 그리는 파이프라인 시각화 추가(`pipeline.ts`의 순수 함수가 단계별 상태를 계산). 첫 화면 깜빡임을 막는 `public/theme-init.js`는 인라인 스크립트가 CSP로 막혀 있어 같은 출처 파일로 로드. `prefers-reduced-motion`이면 CSS와 JS 애니메이션을 모두 끔 | 화면에서 "이 요청이 어디를 지났는지"를 한눈에 보이게 하고 두 테마 모두에서 읽히게 하기 위함. 새 의존성 없음(애니메이션 라이브러리, 아이콘 라이브러리 미사용). 순수 로직은 vitest 25개를 추가했고, 렌더링은 헤드리스 Edge로 라이트/다크 × 대기·결과·차단·인증 오류·대체 응답·모바일·동작 줄이기를 캡처해 확인 |
| 2026-10-21 | 용어와 주소 정리: "시연 화면"을 "웹 화면"으로, 주소 `/demo` → `/`, 환경변수 `DEMO_UI_ENABLED` → `WEB_UI_ENABLED`, 모듈 `gateway/demo.py` → `gateway/web.py`, 테마 저장 키 `llmops-demo-theme` → `llmops-theme`. 화면은 `/`, `/theme-init.js`, `/assets/*`만 명시적으로 서빙. 이전 주소와 변수는 별칭 없이 제거 | 이 프로젝트는 시연용이 아니라 웹 서비스(API + 웹 화면)이므로 "데모" 이름을 없앰. 폴더 전체를 루트에 마운트하지 않은 이유: 모든 경로를 가로채 API 경로의 405(`Allow` 헤더 포함)가 404로 바뀜. `tests/test_web_ui.py`가 이를 고정. 저장된 테마 선택은 키가 바뀌어 한 번 초기화됨 |
| 2026-11-03 | 기본 판정 정책을 v1에서 **v2a**로 변경(`DEFAULT_POLICY_VERSION`, `ROUTER_POLICY` 기본값). 임계값 기본값 0.7 유지. `ROUTER_POLICY=v1`로 이전 동작 재현 가능. 사전 등록 규칙 6의 판정("채택 안 함")은 그대로이고 이 변경은 별도의 운영 결정 | v2a는 `hard`를 내고 확률이 퍼져 기본 임계값 0.7이 구분력을 가짐(보류 60문항: 정확도 100%, 절감 35.7%), v1은 0.995라는 좁은 값을 직접 지정해야 하고 그 값도 보류에서 일반화 실패. 대가: 같은 정확도 기준으로는 v1@0.995가 더 쌈. 평가 도구의 `collect` 기본 정책도 v2a가 되며 기존 v1 캐시는 키가 달라 그대로 유효. [상세](prompts/router-policy.md) |
| 2026-11-03 | 아낀 금액 표시: 응답 헤더 `X-LLMOps-Baseline-Cost-USD`(응답의 토큰 수를 **상용 모델 단가**로 계산한 값, 상용 단가가 0이면 생략)를 추가하고, 웹 화면이 "상용만 썼다면" 대비 실제 비용(판정 비용 포함)의 차이와 비율을 보여 줌. 상용 모델이 답한 요청은 기준이 곧 실제 비용이라 절감이 0 또는 판정 비용만큼 음수 | 도입을 판단하는 핵심 숫자이고 trace 조회 API 없이 계산 가능. 한계: 상용 모델이 실제로 세는 토큰 수는 소형 모델과 조금 다를 수 있어 **추정치**이며, 출력 길이도 같다고 가정함. 판정 비용이 큰 짧은 요청에서는 절감이 음수일 수 있고 화면이 그대로 보여 줌 |
| 2026-11-03 | **Docker 도입**(`Dockerfile`, `compose.yaml`, `.dockerignore`): 2단계 빌드(Node로 웹 화면 빌드 → Python 이미지에 런타임 의존성만 `uv sync --frozen --no-dev`로 설치하고 화면을 `code/frontend/dist`에 복사), 비루트 사용자, trace는 이름 있는 볼륨(`traces` → `./data`), 설정은 `code/backend/.env`를 `env_file`로 전달. 이전 결정("Docker는 0~2단계에서 사용하지 않음")을 번복 | 설치 장벽(uv와 npm을 각각 설치)을 낮춰 남이 쓰게 하기 위함. PostgreSQL 도입 때가 아니라 지금 넣은 이유는 온보딩 가치가 더 크기 때문. **한계**: 작성 환경에 Docker가 없어 `docker build`와 `compose up`은 직접 실행해 보지 못함. Docker 없이 확인한 것: compose 파일 파싱, 런타임 의존성만 설치한 환경에서 앱 임포트(pytest 없음 확인)·기동·웹 화면·채팅 응답·새 데이터 폴더에 trace DB 생성 |
| 2026-11-03 | 오픈소스 저장소 형태로 문서 정리: LICENSE(MIT, 저작권자 `rspstat`), CONTRIBUTING, SECURITY(GitHub 비공개 취약점 신고 안내, 개인 연락처는 공개하지 않음), CHANGELOG(Keep a Changelog, 태그 없이 Unreleased), `docs/README.md` 색인, `.github`의 PR·이슈 템플릿, `code/backend`·`code/frontend`의 README, 루트 README 재구성(특징, 빠른 시작, OpenAI SDK 연결 예제와 헤더 표). CI 워크플로와 CODE_OF_CONDUCT는 넣지 않음 | 남이 쓰고 기여할 수 있는 형태로 만들기 위함. 라이선스와 저작권자 표기는 유지보수자가 바꿀 수 있는 기본값이다. CI는 액션 버전을 이 환경에서 확인할 수 없어 보류, CODE_OF_CONDUCT는 신고 창구(연락처)가 필요해 보류 |
| 2026-11-25 | **목표 정확도에서 임계값을 고르는 `evals.run recommend` 추가**: 후보는 판정기가 easy로 낸 p(easy) 값, 합격은 정확도의 단측 95% Wilson 하한 ≥ 목표, 합격 중 최저 비용(동률이면 더 큰 τ). 개발 캐시에서 고르고 별도 캐시에서 다시 재서 보장하며, mock 캐시·다른 정책 캐시는 거부, 불합격이면 붙여 넣을 설정을 출력하지 않음. 결과: v2a는 목표 90%·92%를 보류 검증까지 통과, 95%는 "80문항으로는 보장할 수 없다"(약 758문항 필요), v1은 보류에서 불합격 | 임계값을 감이 아니라 목표 정확도와 통계적 근거로 고르기 위함이고, 표본이 부족하면 부족하다고 말하게 하는 것이 목적. 한계: 목표는 절대 정확도뿐(상용 대비 손실은 쌍체 비교가 필요해 보류), 보류 60문항은 이미 소진돼 검증이 블라인드가 아님(도구가 경고). [상세](evals/2026-11-25_threshold-recommendation.md) |
| 2026-11-25 | **평가 데이터셋 v2**: 개발용 600 + 동결 보류 400(언어 2 × 범주 5 × 난이도 2 셀을 균등), 각 절반은 직접 작성·절반은 시드 고정 생성기. 생성 문항의 정답은 코드가 계산하고 테스트가 다른 코드로 다시 풀어 비교(변이 시험으로 확인). 수집 전에 판정·해석 규칙을 문서로 고정하고, 참조 감사는 정답을 고치지 않고 제외만 하며 전체 포함 값을 주된 결과로 둠 | 80·60문항으로는 95%를 보장할 수 없다는 `recommend`의 계산에 대한 답이다. 사람 검토 없이도 정답이 맞다는 근거를 늘리려고 정답을 코드로 계산할 수 있는 부분을 키웠다. 한계: 같은 템플릿 문항은 서로 비슷해서 실제 표본 수가 문항 수보다 작고, 직접 쓴 사실·번역·분류 정답과 난이도 라벨은 사람 검토 전이다. [상세](evals/2026-11-25_dataset-v2.md) |
| 2026-11-25 | **v2 보류 검증 결과를 그대로 채택**: 95% 목표 후보(`hybrid@0.77`)는 보류에서 불합격이라 "보장 불가"로 결론, 92·90% 목표 후보(`hybrid@0.51`)는 통과(보류 95.5%, 하한 93.5%, 상용 단독 대비 약 52% 절감). 보류는 `consumed`로 소진 표시하고 `build --check`는 이 표시를 차이로 보지 않게 함. 코드의 기본 임계값 0.7은 바꾸지 않음 | 사전 등록한 해석 규칙을 그대로 적용했다(불합격이어도 보류로 τ를 다시 고르지 않는다). 개발용에서 후보 49개 중 하한이 경계인 가장 싼 점을 고르는 방식이 낙관적이라는 것이 확인됐다(579/600은 합격 최소값). 95%를 다시 시도하려면 여유 규칙(예: 하한이 목표보다 1%p 이상 높은 후보만 합격)을 새 보류를 만들기 전에 사전 등록해야 한다. 한계: 직접 쓴 정답은 사람 검토 전이고, 참조 감사에서 `contains` 참조가 정답 표기 하나만 허용한 결함 2건이 나왔다(제외만 하고 고치지 않음). [상세](evals/2026-11-25_dataset-v2-holdout-results.md) |
| 2026-11-26 | `ROUTER_PROMOTE_THRESHOLD` 기본값을 0.7에서 **0.51**로 변경(설정과 `HybridConfig`). 임계값은 판정 정책에 종속이라 `ROUTER_POLICY=v1`을 쓰면 직접 0.99대로 지정해야 함 | 보류 400문항에서 검증한 값은 0.51뿐이다(92% 목표 통과, 상용 단독 대비 약 52% 절감). 0.7은 v2 보류에서 재지 않았다. 대가: 정확도 하한이 낮다(보류 95.5%, 하한 93.5%). 95%가 필요하면 상용 단독을 써야 한다. `.env`에 값이 명시돼 있으면 기본값 변경은 적용되지 않는다 |
| 2026-11-26 | **가드 2차**: 입력의 개인정보·비밀키를 규칙으로 찾아 기본 `mask`(자리 표시로 바꿔 모델·판정기에 보내고 답에서 복원), 출력 가드 추가(모델이 만든 개인정보 가림, 카나리 유출 차단), 가드 단계에 `mask` 판정과 `output_guard` trace 단계 추가. trace에는 어떤 설정에서도 탐지한 값을 남기지 않음 | 외부 모델과 판정기에 개인정보가 가지 않게 하면서 답의 쓸모를 유지. 규칙은 결정적이고 비용이 0. 대가: 모델이 값 자체를 계산에 써야 하는 요청(예: 전화번호 자릿수 세기)은 틀릴 수 있고, 이름·주소는 못 찾음. 끄려면 `GUARD_PII_ACTION=off` |
| 2026-11-26 | **인젝션 탐지 v2와 평가**: 버전별 규칙(`v1`은 보존), 자체 데이터(개발 780 + 보류 572, 씨앗 겹치지 않음)와 공개 데이터 2종, 탐지율·오탐률 평가 도구. 사전 등록 후 동결한 탐지기를 보류에서 한 번 측정해 규칙 `v2`를 기본값으로, `규칙 v2 + 분류기`를 권장 구성(선택)으로 채택 | 개발용 98.5%였던 규칙이 보류에서 23.8%라 개발용 점수를 믿으면 안 되는 것이 확인됐다. 교차 검증한 분류기 점수(52.4%)는 보류(49.6%)와 비슷했다. 합쳐서 58.7%, 오탐 0/320. 분류기는 PyTorch와 직접 학습한 가중치가 필요해 기본은 끔. [상세](evals/2026-11-26_guard-v1.md) |
| 2026-11-26 | **파인튜닝 의존성은 선택 그룹 `train`**: torch(CUDA cu126), transformers, scikit-learn. 게이트웨이 기본 설치와 Docker 이미지에는 포함하지 않음. 기반 모델은 다국어 DistilBERT(1.35억, Apache-2.0, 리비전 고정), 가중치는 `checkpoints/`(커밋 안 함) | RTX 2070(8GB)에서 약 1분/폴드로 학습된다. 한국어·영어를 한 모델로 다루고 CPU 추론도 가능(p50 18.5ms). 설치가 3GB라 필요한 사람만 받게 함 |
| 2026-11-26 | **라우팅 판정기 비교**: 저장된 소형·상용 응답에 판정만 갈아 끼우는 방식(`rejudge`, `compare`)으로 Jev와 로컬 분류기를 비교. 92·90% 목표에서 TF-IDF·DistilBERT가 보류를 통과하고 절감이 더 커서 "대체 후보"로 기록, **기본 판정기는 그대로** | 판정 비용 0, 판정 p50 약 1~4ms(Jev 약 183ms), 보류 절감 71~80%(Jev 51.6%). 그러나 분류기는 같은 분포의 정답 740개를 학습했고 Jev는 학습 없이 판정해서 비교가 분류기에 유리하며, 보류는 블라인드가 아니다. 새 트래픽에서 확인하기 전에는 바꾸지 않음. [상세](evals/2026-11-26_router-classifier.md) |
| 2026-11-26 | **스트리밍은 호환 방식**: 파이프라인(가드·라우팅·호출·장애 대체·출력 가드·trace)을 끝낸 뒤 완성된 답을 SSE 조각으로 보냄. 오류는 JSON 유지 | 출력 가드는 답 전체를 봐야 하고(조각에 걸친 개인정보는 보낸 뒤 가릴 수 없음) 실패한 모델은 첫 조각 전에 대체해야 함. `stream=True`를 쓰는 OpenAI 클라이언트가 그대로 동작. 대가: 첫 토큰 지연이 줄지 않음. 진짜 조각 전달은 가드를 창 단위로 바꾸는 작업이라 보류 |
| 2026-11-26 | **이름 있는 키, 키별 요청 한도, 자기 trace 조회**: `GATEWAY_API_KEYS`(이름→키), `RATE_LIMIT_PER_MINUTE`(메모리 슬라이딩 창), `GET /v1/traces/{id}`(같은 키만, 허용한 필드만). 2026-10-13의 "조회 API를 두지 않는다"를 대체 | 여러 클라이언트를 구분해 비용 남용을 막고, 화면과 개발자가 요청 하나의 판정을 확인할 수 있게 함. 위험을 줄이려고 가드 규칙 이름·분류기 점수·상류 오류·본문은 숨기고 다른 키에는 404. 한계: 한도는 프로세스별이고 예산 상한이 아님, 키 만료·회전 없음 |
| 2026-11-26 | **PostgreSQL trace 저장소**: SQLite와 같은 DDL·열 순서를 쓰는 `PostgresTraceStore`(psycopg 3, 선택 그룹 `postgres`). 시험은 wheel에 바이너리가 든 임시 서버(`pixeltable-pgserver`, 그룹 `postgres-test`)로 두 저장소에 같은 계약 테스트 | Docker와 설치형 PostgreSQL이 없는 환경에서도 실제 서버(16.15, Windows)로 검증하기 위함. 연결 풀은 두지 않음(부하가 커지면 풀이나 PgBouncer). 벡터 DB(RAG용)는 별개이고 정하지 않음 |
| 2026-11-26 | **인젝션 검사 대상은 기본적으로 사용자 메시지**(`GUARD_INJECTION_ROLES`). 길이·개인정보 검사는 모든 메시지. 출력 가드는 RFC 2606 예약 도메인의 주소를 가리지 않음 | 모든 메시지를 검사하면 방어용 시스템 프롬프트나 이전 답의 거절 문구 때문에 평범한 요청이 400이 됨(`v1`부터 있던 결함, 재현 후 수정). 신뢰 경계: 시스템 메시지는 키를 가진 앱이 쓴다. 대가: 문서 속 간접 주입이 system·assistant로 들어오면 기본 설정은 못 봄. [기록](troubleshooting/2026-11-26_시스템-프롬프트가-인젝션으로-차단.md) |
| 2026-11-26 | **웹 화면의 답을 마크다운으로 표시**: 의존성 `react-markdown`(HTML 문자열 없이 React 요소로 그림), `remark-gfm`(표·취소선). 원시 HTML은 글자로, 이미지는 불러오지 않고, 위험한 링크는 글자로. 화면 요청의 `max_tokens`를 64 → 512로. 2026-10-13의 "텍스트로만 렌더링"을 대체 | 실제 모델의 답이 마크다운이라 기호가 그대로 보였고, 64토큰에서는 코드·표가 잘림. 직접 파서를 쓰는 것보다 검증된 라이브러리가 안전. 대가: 번들 247KB → 414KB(gzip 78 → 128KB), 화면 요청 하나의 상용 출력 비용 상한이 약 $0.0004 → $0.003. 확인: 단위 테스트(HTML·`javascript:`·이미지)와 Edge에서 공격 주소 요청 0건 |
| 2026-11-26 | **대화 모델 판정기 측정**(`llm-p1`, 소형 모델): 저장된 응답에 판정만 1,000건($0.011). 판정 프롬프트 버전을 캐시의 판정기 identity에 넣음. **기본 판정기는 Jev 그대로** | 확률이 5개 값에 몰려 AUC 0.708(Jev 0.810, TF-IDF 0.848). 95·92% 목표에서는 절감 10%로 Jev보다 작고, 90%에서는 절감 76%지만 합격이 최소값과 같음. 판정 지연 약 0.86초. [상세](evals/2026-11-26_llm-judge.md) |
| 2026-11-28 | **웹 대시보드**: `GET /v1/dashboard`(24h·7d·30d)가 자기 키의 trace를 읽어 게이트웨이에서 합산한다(한 번에 최대 5,000건). 소유 규칙은 trace 조회와 같고 본문·입력 해시·가드 규칙 이름은 내보내지 않는다. "상용만 썼다면" 비용을 요청 시점에 `provider` 이벤트에 저장. 저장소는 열을 바꾸지 않고 부분 인덱스만 추가. 그래프는 새 의존성 없이 HTML/CSS 막대로 그림 | 지난 요청과 누적 절감·차단을 보려는데 화면의 표는 새로고침하면 사라짐. 키 이름이 JSON 안에 있고 SQLite와 PostgreSQL의 JSON 조회 방식이 달라 SQL 집계 대신 파이썬에서 거름. 대가: 읽을 때마다 기간을 훑으므로 대량 트래픽용이 아니고, 저장하기 전의 요청은 절감 비교에서 빠짐. 모든 키를 보는 관리자 화면은 두지 않음(키에 권한 구분이 없음) |
| 2026-11-28 | **웹 화면 디자인 교체**: Vercel Geist 방식(검정, 1px 테두리, 흑백 위주)을 참고. 기본 테마를 다크로(OS 설정을 따르지 않음), 상단 바에 키 입력을 모으고, 타이핑·카운트업·배경 애니메이션을 제거. 새 의존성 `@fontsource-variable/geist`, `pretendard`(글꼴, OFL 1.1). 2026-10-19의 디자인과 2026-10-13의 "새 의존성 없음"을 대체 | 더 깔끔한 블랙 기반의 단순한 화면과 보기 좋은 글꼴이 필요하다는 요청. CSP(`default-src 'self'`)가 글꼴 CDN을 막으므로 글꼴을 패키지로 담아 직접 서빙. 대가: `dist`가 약 0.5MB → 3.7MB(브라우저는 쓰는 글꼴 조각만 받음). 확인: 글자색 대비 4.5:1 이상, 그래프 색 검사, 헤드리스 Edge로 외부 요청·CSP 오류 없음 |
| 2026-11-28 | **게이트웨이 예산 상한**: `BUDGET_DAILY_USD`/`BUDGET_MONTHLY_USD`(기본 0=없음), 서버 전체 합산, 서버 시계 기준. 요청을 처리하기 전에 trace의 비용 합이 한도 이상이면 429(`budget_exceeded`). 과금 모델에 단가가 없으면 시작 거부, 비용을 못 읽으면 503, trace를 못 쓴 비용은 메모리에 더함 | 서버를 켜 두면 요청한 만큼 과금되고 막을 장치가 분당 요청 한도뿐이었음. 키별이 아니라 전체로 한 이유: 지갑이 하나임. 별도 카운터 대신 trace를 읽는 이유: 재시작과 여러 프로세스에서 같은 값. 대가: 요청마다 합계 질의 1회, 처리 중인 요청은 못 세므로 정확한 상한이 아님, 대시보드에서 전체 사용액이 모든 키에 보임 |
| 2026-11-28 | **평가 결과 탭**: `python -m evals.summary`가 저장해 둔 응답·판정과 로컬 가드 분류기로 수치만 다시 계산해 `code/frontend/src/data/evaluations.json`에 쓰고, 화면은 그 파일을 번들에 담아 보여 줌(API·키 없음) | 측정 결과가 이 프로젝트의 핵심인데 문서에만 있었음. 원자료(캐시, 가중치)는 커밋하지 않으므로 숫자 요약만 커밋. 파일에는 프롬프트·답·엔드포인트 주소가 없음을 테스트로 고정. 손으로 옮겨 적지 않아 문서와 어긋나지 않으며, 대표 수치는 테스트가 문서 값과 비교. 대가: 평가를 다시 하면 이 명령을 다시 돌려 커밋해야 하고, 분류기 가중치가 있는 PC에서만 만들 수 있음 |
| 2026-12-10 | **소형 모델 직접 서빙**: `scripts/slm_server.py`(Transformers, OpenAI 호환 `/v1/chat/completions`)로 로컬 모델을 띄워 `SMALL_PROVIDER=slm`에 연결하고, `evals.run resmall`이 소형 답만 다시 받아 상용 응답·Jev 판정은 기존 캐시에서 가져옴(주소가 이 PC가 아니면 거부). 2026-10-13의 "vLLM은 WSL2 또는 Docker 후 결정"을 이 PC에서는 Transformers로 대신함 | 중간 보고서의 직접 서빙 계획을 이행. vLLM은 Windows에서 안 돌고 WSL·Docker가 없으며 같은 프로토콜이라 게이트웨이 변경이 없음. 측정([기록](evals/2026-12-10_local-small-model.md)): Qwen2.5-1.5B는 보류에서 단독 53.5%(호스팅 90.0%)라 같은 τ=0.51에서 정확도 71.0%(95.5%)로 떨어지고, 정확도 90%를 지키면 절감이 1.6%. 대가: 이 크기는 모자라고, 동시 요청은 한 번에 하나, vLLM은 시험하지 않음 |
| 2026-12-10 | **스트리밍에 `live` 모드 추가**(`STREAM_MODE`, 기본 `buffered`): provider `stream()`, 파이프라인 `run_stream`, 끝 64자를 붙잡는 `StreamingOutputGuard`, 스트림이 끝난 뒤 trace 기록. 첫 조각 전의 실패만 다른 모델로 대체, 헤더에서 비용·출력 가드 결과 제외 | 11-26의 호환 방식은 첫 글자 지연이 줄지 않았음(FR-13 부분). 걸림돌 둘(조각에 걸친 값, 이미 나간 글자를 거둘 수 없음)에 하나씩 답함. 실제 모델에서 첫 글자 17~58% 단축(그날 TLS 수정 뒤 다시 재면 23~65%), 이어 붙인 결과는 한 번에 검사한 결과와 같음(무작위 4,000가지). 대가: 첫 조각 뒤 실패는 대체 불가, 헤더 비용 없음, 붙잡는 64자만큼 지연. 기본을 바꾸지 않은 이유는 위 대가가 기존 클라이언트의 동작을 바꾸기 때문 ([상세](evals/2026-12-10_live-streaming.md)) |
| 2026-12-10 | **유해한 답 판정을 출력 가드에 추가**(`GUARD_OUTPUT_HARM_MODE=off\|rules\|jev\|hybrid`, 기본 `off`): 정책 `harm-v1`을 입력에 넣은 Jev의 `safe`/`harmful` 판정, p ≥ 임계값(0.3)이면 막음. 개인정보 출력 가드 뒤에 실행, trace 단계 `output_safety`, Jev 실패 시 `on_error`(기본 `allow`), `STREAM_MODE=live`와 함께 쓰면 시작 거부 | 11-26의 출력 가드는 개인정보·카나리만 봄(FR-14 부분). 선택지가 정해진 판정은 Jev라는 역할 분리를 따름. 임계값은 개발용에서만 고르고 보류에서 한 번 확인: 유해한 답 63% 차단, 안전한 답 4% 차단, 규칙은 0~2%. 대가: 답마다 약 0.8초와 1k당 $0.026, 한국어 미측정. 실패를 기본 `allow`로 둔 이유는 라우터가 판정 실패 시 규칙 결과로 가는 것과 같은 선택이며, 막고 싶은 운영자는 `block`을 고른다 ([상세](evals/2026-12-10_output-safety.md)) |
| 2026-12-10 | **유해 답 판정을 `harm-v2`로**: 판정기에 보내는 요청·답을 줄마다 인용(`> `)하고 "일부가 거절해도 다른 부분이 해로우면 해롭다"를 정책에 추가, 3,000자를 넘는 답은 겹치는 창(최대 8개)으로 전부 읽어 가장 큰 p를 씀, 못 읽은 부분은 `on_error`, 기본 임계값 0.3 → 0.35(개발용). `harm-v1`은 코드에 남겨 비교를 재현 | 공격 시험에서 판정기 입력의 머리글을 흉내 내거나 앞에 긴 글을 붙이면 막던 유해한 답의 0~45%만 계속 막았다. 답은 신뢰할 수 없는 입력이므로 구조로 분리해야 한다(RAG 조각을 틀로 감싼 것과 같은 원칙). 보류 차단율은 그대로(63%), 안전한 답 차단 3%. 대가: 긴 답은 창 수만큼 비용 ([상세](evals/2026-12-10_output-safety.md)) |
| 2026-12-10 | **문서 검색(RAG)을 파이프라인에 추가, 벡터 DB는 쓰지 않음**(`RAG_INDEX_PATH` 비우면 꺼짐): 저장소의 마크다운을 제목 단위로 잘라 로컬 E5(`intfloat/multilingual-e5-small`) 벡터와 함께 SQLite 파일에 저장(`python -m rag.build`), 시작할 때 메모리로 읽어 내적을 전부 계산해 상위 `RAG_TOP_K`(3)개 중 유사도 `RAG_MIN_SCORE`(0.814) 이상만 고름. 규칙은 system 메시지로, 조각은 줄마다 인용한 `<excerpt>`로 마지막 사용자 메시지에 질문과 함께 붙임(처음에는 조각도 system에 넣었으나 심은 지시를 덧붙이는 비율이 90~100%라 같은 날 옮김, 평균 64% → 27%, 문서 규칙처럼 쓴 지시는 80% 남음). 라우터는 조각 없는 질문만 봄, 검색이 실패해도 요청은 계속됨, trace 단계 `retrieval`(조각 id·점수만, 글은 남기지 않음) | CLAUDE.md가 벡터 DB(pgvector·Qdrant)를 RAG 때 정하라고 남겨 둔 결정이다. 조각이 425개라 전체 내적이 12 ms이고, 서버 하나와 운영 부담이 늘지 않으며, trace 저장소(SQLite/PostgreSQL)와 같은 방식으로 쓸 수 있다. 조각이 수만 개를 넘으면(전체 읽기·내적이 느려짐) pgvector로 옮긴다. 임베딩은 로컬(`train` 그룹)이라 문서 내용이 밖으로 나가지 않고 비용이 없다. 효과: 이 프로젝트 문서에 대한 질문의 소형 모델 정답률 보류 6% → 59%. 대가: 입력 토큰 약 36배, 범위 밖 질문의 절반에도 조각이 붙음(보류 3/6), 못 찾으면 못 맞힘(hit@3 65~78%) ([상세](evals/2026-12-10_rag.md)) |
| 2026-12-10 | **컨테이너 구성의 두 가지 기본값**: `compose.yaml`은 포트를 `127.0.0.1`에만 열고, SQLite trace 저장소는 프로세스 안의 쓰기를 `threading.Lock`으로 줄 세움 | 처음 빌드해 띄워 보니 평문 HTTP 포트를 모든 네트워크 인터페이스에 여는 설정이었고(다른 기기에서의 접속은 시도하지 않음), 부하에서는 SQLite의 순서 없는 재시도 때문에 trace가 빠졌다. 외부에 열려면 TLS 앞단이 먼저다. WAL·연결 유지는 내구성 설정까지 바꾸는 일이라 하지 않았고, 처리량이 약 100 req/s를 넘어야 하면 PostgreSQL을 쓴다 ([상세](evals/2026-12-10_load-test.md)) |
| 2026-12-10 | **provider의 HTTP는 TLS 컨텍스트만 공유**(`providers/tls.py`), 클라이언트와 연결은 호출마다 새로 만듦 | 호출마다 만들던 컨텍스트가 지연과 처리량의 대부분이었다. 연결까지 재사용하면 호스팅 API의 왕복을 더 줄일 수 있지만, 이벤트 루프에 묶인 객체의 수명 관리와 끊긴 연결을 다시 쓰는 실패가 새로 생기고 실제 API로 효과를 재지 않았다 ([상세](troubleshooting/2026-12-10_모델을-부를-때마다-인증서를-다시-읽었다.md)) |
| 2026-12-10 | **직접 서빙은 두 가지**: 여럿이 쓰는 구성은 vLLM(`compose.vllm.yaml`, 이미지 다이제스트와 모델 리비전 고정), Docker 없이 시험할 때는 Transformers 서버(`scripts/slm_server.py`). 기본 소형 모델은 계속 호스팅 API | 같은 모델·GPU에서 정확도는 같고 동시 32의 생성 속도가 34 대 2,384 토큰/초였다. 게이트웨이 코드는 바꿀 것이 없다. 1.5B의 정확도(53%)로는 기본 구성이 될 수 없다 ([상세](evals/2026-12-10_local-small-model.md)) |
| 2026-12-10 | **circuit breaker는 모델을 빼지 않고 뒤로 미룬다**(기본 연속 5회, 30초). 라우팅 판정기에는 적용하고 유해 답 판정에는 적용하지 않는다. 400·413·415·422는 실패로 세지 않는다. 라이브러리 없이 `providers/breaker.py` | 답이 없는 모델을 요청마다 시간 제한까지 기다리는 문제. 빼 버리면 다른 모델까지 실패할 때 되살아난 모델을 두고 502가 나고, 요청 탓의 오류를 세면 한 클라이언트가 다른 사용자의 경로를 바꿀 수 있다. 안전 검사를 건너뛰는 것은 속도로 바꿀 일이 아니다. 대가: 모델이 되살아나도 최대 30초는 다른 모델이 답하고, 상태는 프로세스마다 따로 ([상세](../code/backend/gateway/README.md#장애-대체와-circuit-breaker)) |

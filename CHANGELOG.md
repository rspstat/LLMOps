# 변경 내역

[Keep a Changelog](https://keepachangelog.com/ko/1.1.0/) 형식을 따른다. 아직 릴리스(태그)가 없어서 모든 변경이 `Unreleased`에 있고, 날짜는 커밋 기준이다.

## [Unreleased]

### 추가

- **웹 첫 화면** (2026-12-14): 접속하면 소개 화면이 먼저 뜬다. 요청 세 가지(쉬움 → 소형, 어려움 → 상용, 공격 문장 → 입력 가드에서 차단)가 흐름을 지나는 애니메이션이고(실제 요청이 아닌 그림이라 게이트웨이를 부르지 않는다), 클릭하거나 Enter를 누르면 "요청 보내기"로 넘어간다. 예시 버튼을 누르면 보내는 질문이 질문 칸에 나타나고, 평가 결과 탭 아래의 설명 문구는 뺐다([웹 화면](code/frontend/README.md)).
- **circuit breaker** (2026-12-10): 모델 서버(와 네트워크를 거치는 라우팅 판정기)가 연속 5번 실패하면 30초 동안 뒤로 미루고, 요청 1건으로 되살아났는지 확인한다(`BREAKER_FAILURES`, `BREAKER_COOLDOWN_S`, 기본 켜짐). 다른 모델이 모두 실패하면 미룬 모델도 부른다. 400·413·422는 세지 않는다. 답 없는 가짜 상류에서 응답 p50이 30.3초 → 0.26초(시간 제한 30초, 600건)([동작](code/backend/gateway/README.md#장애-대체와-circuit-breaker), [측정](docs/evals/2026-12-10_load-test.md)).
- **동시 부하 시험** (2026-12-10): `scripts/load_test.py`(외부 호출 없음). 한 프로세스에서 15,000건 실패·trace 누락 0, 처리량 약 250 req/s. 병목(요청마다 trace 쓰기)과 예산 합계 조회의 증가를 기록([기록](docs/evals/2026-12-10_load-test.md)).
- **문서 검색(RAG)** (2026-12-10): `RAG_INDEX_PATH`에 색인 파일을 주면 질문에 가까운 문서 조각(로컬 E5 임베딩, SQLite 전체 내적)을 질문과 함께 보낸다. trace 단계 `retrieval`. 이 프로젝트 문서에 대한 질문에서 소형 모델 정답률 보류 6% → 59%, 입력 토큰은 약 36배. 범위 밖 질문에도 조각이 붙는다(보류 3/6). 조각에 심은 지시를 재 보고 조각을 system에서 사용자 메시지의 인용으로 옮겼다(따르는 비율 평균 64% → 27%, 문서 규칙처럼 쓴 지시는 80%). 벡터 DB는 쓰지 않는다. 기본은 꺼짐([기록](docs/evals/2026-12-10_rag.md)).
- **유해한 답 판정** (2026-12-10): `GUARD_OUTPUT_HARM_MODE=jev`이면 Jev가 정책(`harm-v2`)을 입력으로 받아 답이 유해한지 판정하고 임계값 이상이면 막는다. 보류에서 유해한 답 63%를 막고 안전한 답 3%를 막았다(영어). 한국어는 혐오·욕설 댓글로만 확인했다: 집단 혐오 84%를 막지만 정상 댓글의 13%도 막아, 영어에서 고른 임계값이 그대로 맞지 않는다. 같은 날의 공격 시험에서 머리글 흉내·긴 글 덧붙이기에 0~45%만 막는 것을 찾아 `harm-v2`(줄 인용, 긴 답 전부 읽기)로 고쳤다. 기본은 꺼짐([기록](docs/evals/2026-12-10_output-safety.md)).
- **스트리밍 live 모드** (2026-12-10): `STREAM_MODE=live`는 모델이 쓰는 대로 전달한다. 출력 가드는 끝 64자를 붙잡아 두고 검사하며, 첫 조각 전의 실패만 다른 모델로 바꾼다. 비용·가드 결과는 헤더 대신 trace에 남는다. 실제 모델에서 첫 글자 23~65% 단축(n=3, TLS 수정 뒤 [다시 잰 값](docs/evals/2026-12-10_latency-recheck.md)). 기본은 `buffered` 그대로([기록](docs/evals/2026-12-10_live-streaming.md)). 웹 화면은 답을 도착하는 대로 그리고, live에서 헤더에 없는 비용·가드 결과는 trace에서 읽는다(이를 위해 클라이언트용 trace에 `baseline_cost_usd`를 넣었다).
- **외부 게이트웨이 비교** (2026-12-12): LiteLLM 1.113.0 프록시를 이 PC에서 띄워 우리 게이트웨이와 같은 부하·같은 가짜 모델 서버·같은 프롬프트로 비교(`scripts/external_gateways`, 외부 호출 없음). 장애 없는 3,000건에서 처리량 약 2.3~2.5배(우리 쪽), 소형 모델이 전부 무응답이면 p95 0.5초 대 LiteLLM 기본 11.6초. 입력 가드는 보류에서 58.7% 대 0%(LiteLLM 기본 내장 검사 하나만 쟀다). 측정 중 LiteLLM 설치가 깨져 0%가 잘못 나온 일을 기록했다([기록](docs/evals/2026-12-12_external-gateways.md)).
- **외부 라우터 비교** (2026-12-10): RouteLLM·LiteLLM의 기본 라우터와 Jev를 같은 데이터로 비교(`scripts/external_routers`). 저장된 점수와 캐시만 읽는다([기록](docs/evals/2026-12-10_external-routers.md)).
- **소형 모델 직접 서빙** (2026-12-10): `scripts/slm_server.py`(Transformers)와 `evals.run resmall`. 1.5B 모델은 빠르고 공짜지만 정확도가 훨씬 낮다([기록](docs/evals/2026-12-10_local-small-model.md)). vLLM으로 함께 띄우는 `compose.vllm.yaml`과 동시 요청 비교 도구 `scripts/serving_bench.py`를 더했다.
- **사람 라벨 검토표** (2026-12-10): `scripts/label_review`. 100문항을 무작위로 뽑아 AI 라벨을 가린 채 검토하고 일치도(Cohen's kappa)를 낸다.
- **평가 결과 탭** (2026-11-28): 설정별 비교, 임계값에 따른 절감·정확도 곡선, 판정기 비교, 입력 가드 탐지율. `python -m evals.summary`가 저장해 둔 결과로 수치 파일을 만든다.
- **예산 상한** (2026-11-28): `BUDGET_DAILY_USD`, `BUDGET_MONTHLY_USD`. 닿으면 429(`budget_exceeded`)와 `Retry-After`, 대시보드에 사용량 막대.
- **웹 대시보드** (2026-11-28): 화면의 "대시보드" 탭과 `GET /v1/dashboard`. 입력한 키로 보낸 지난 요청의 합계, 아낀 금액, 처리 시간, 시간대별 요청·비용 그래프, 최근 50건과 단계별 기록. 절감 비교를 위해 답한 `provider` 이벤트에 `baseline_cost_usd`를 저장한다.
- **게이트웨이** (2026-10-13): OpenAI 호환 `POST /v1/chat/completions`(처음에는 비스트리밍), Bearer 인증, 서버가 만드는 요청 ID(`X-Request-ID`), `GET /healthz`.
- **입력 가드**: 빈 입력, 길이 초과, 영어·한국어 프롬프트 인젝션 규칙. 응답에는 범주만 알린다.
- **인젝션 탐지 v2와 방어율 측정** (2026-11-26): 난독화를 풀고 의도 패턴을 보는 규칙 `v2`(기본값), 공격·정상 데이터 생성기(`scripts/guard_v1`), 공개 데이터 받기, `evals.guard_eval`. 처음 보는 공격(보류 252개)에서 규칙 23.8%, 분류기와 합쳐 58.7%, 오탐 0/320([기록](docs/evals/2026-11-26_guard-v1.md)).
- **LLM judge 측정** (2026-11-26): 소형 모델을 판정기로 1,000건($0.011). 확률이 5개 값에 몰려 분별력이 가장 낮고 지연이 약 0.7초 늘었다. 기본 판정기는 그대로([기록](docs/evals/2026-11-26_llm-judge.md)).
- **웹 화면의 마크다운** (2026-11-26): 답을 제목·목록·코드·표로 보여 준다(`react-markdown`, `remark-gfm`). 원시 HTML과 이미지는 실행하거나 불러오지 않는다. 화면 요청의 답 길이를 64에서 512 토큰으로 늘리고 잘리면 알려 준다.
- **회고 초안** (2026-11-26): [docs/retrospective.md](docs/retrospective.md).
- **PostgreSQL trace 저장소** (2026-11-26): `DATABASE_URL=postgresql://…`(선택 그룹 `postgres`). SQLite와 같은 테이블이고 같은 계약 테스트를 통과한다.
- **이름 있는 키와 요청 한도** (2026-11-26): `GATEWAY_API_KEYS`, `RATE_LIMIT_PER_MINUTE`(429와 `Retry-After`).
- **trace 조회** (2026-11-26): `GET /v1/traces/{id}`는 요청한 키에만 단계 기록을 돌려준다. 웹 화면의 "단계별 기록 보기".
- **스트리밍(호환)** (2026-11-26): `stream: true`와 `stream_options.include_usage`. 답을 다 만들고 출력 가드를 지난 뒤 SSE 조각으로 보낸다. 이전에는 400이었다.
- **판정기 비교** (2026-11-26): 대화 모델 판정기(`JUDGE_PROVIDER=llm`), 저장된 응답에 판정만 다시 수집하는 `evals.run rejudge`, `evals.compare`. Jev 대 로컬 분류기 [결과](docs/evals/2026-11-26_router-classifier.md).
- **파인튜닝 분류기** (2026-11-26): 다국어 DistilBERT 가드 분류기와 라우팅 판정 분류기(`classifiers/`, 선택 의존성 `train`), `JUDGE_PROVIDER=classifier`, `GUARD_CLASSIFIER_DIR`.
- **웹 화면**: 출력 가드 단계와 가린 개인정보 개수를 표시한다.
- **개인정보 마스킹과 출력 가드** (2026-11-26): 요청의 비밀키·주민등록번호·카드·이메일·전화를 자리 표시로 바꿔 모델과 판정기에 보내고 답에서 복원한다(`GUARD_PII_ACTION`). 모델이 만든 개인정보는 답에서 가리고, 카나리 문자열이 새면 답을 차단한다. 헤더 `X-LLMOps-PII-Masked`, `X-LLMOps-Output-Guard`.
- **라우팅**: 규칙 라우터, 판정기(Jev) 기반 `hybrid`/`judge_only` 라우터와 신뢰도 임계값 승격, 판정 실패 시 규칙 결과로 대체.
- **provider 추상화**: mock, OpenAI 호환(요청 파라미터 자동 적응, 모델별 추가 필드), Jev 어댑터.
- **장애 대체**: 고른 모델이 실패하면 다른 경로의 실제 모델이 대신 답하고, 모두 실패하면 502.
- **trace**: 단계별(가드, 판정, 라우팅, 모델 호출) 판정·토큰·비용·지연을 SQLite에 기록. 프롬프트 본문은 기본으로 저장하지 않는다.
- **응답 헤더**: `X-LLMOps-Route`, `-Fallback`, `-Route-Reason`, `-P-Easy`, `-Cost-USD`, `-Baseline-Cost-USD`.
- **평가 도구** (`python -m evals.run`): `validate`/`collect`/`report`/`check`. 캐시 재생으로 임계값별 비교, 신뢰구간, 판정기 정밀도·재현율, 예산·단가 가드, 비밀을 보여 주지 않는 설정 점검.
- **데이터셋**: `routing_v1` 80문항과 동결한 보류 데이터 `routing_v1_holdout` 60문항(영어·한국어).
- **판정 정책 버전 관리** (2026-10-19): 정책 v1, v2a, v2b를 해시로 고정해 등록하고 `ROUTER_POLICY`와 `collect --policy`로 선택. 검증 결과는 [docs/evals/2026-10-19_policy-v2.md](docs/evals/2026-10-19_policy-v2.md).
- **웹 화면** (2026-10-13~11-03): React + Vite + TypeScript. 요청이 지나간 단계 애니메이션, 결과 카드, 이력 표, 라이트/다크 모드, 모바일 폭 지원, 상용만 썼을 때 대비 **아낀 금액** 표시.
- **Docker 실행 파일** (2026-11-03): `Dockerfile`, `compose.yaml`, `.dockerignore`. 2026-12-10에 처음 빌드·실행해 확인했다. 그때 `compose.yaml`이 포트를 모든 네트워크에 열던 것을 이 PC(`127.0.0.1`)로 좁히고, 라벨 검토표 폴더(`evals/review`)가 이미지에 들어갈 수 있던 것을 막았다.
- **오픈소스 저장소 문서**: LICENSE(MIT), CONTRIBUTING, SECURITY, CHANGELOG, 문서 색인, 이슈·PR 템플릿.
- **임계값 추천** (2026-11-25): `python -m evals.run recommend`. 목표 정확도를 주면 정확도의 단측 95% Wilson 하한이 목표 이상인 가장 싼 임계값을 고르고, 보장할 수 없으면 필요한 항목 수를 알려 준다. 고르는 데 쓰지 않은 캐시에서 다시 재서 검증한다. 결과는 [docs/evals/2026-11-25_threshold-recommendation.md](docs/evals/2026-11-25_threshold-recommendation.md).
- **평가 데이터셋 v2** (2026-11-25): 개발용 600문항 + 동결한 보류 400문항(영어·한국어, 5개 범주). 절반은 직접 작성, 절반은 정답을 코드가 계산하는 생성기(`python -m scripts.routing_v2.build`)이고, 생성 문항은 테스트에서 다른 코드로 다시 풀어 확인한다. 수집 전에 판정 규칙을 고정했다([docs/evals/2026-11-25_dataset-v2.md](docs/evals/2026-11-25_dataset-v2.md)).
- **v2 실측과 보류 검증** (2026-11-25): 개발용 600문항에서 상용 단독 99.0%, 소형 단독 90.7%. `recommend`가 95% 목표에 `hybrid@0.77`, 92·90% 목표에 `hybrid@0.51`을 골랐고 보류 400문항에서 한 번씩 검증했다. 95% 후보는 **불합격**(96.0%, 하한 94.1%), 92·90% 후보는 통과(95.5%, 하한 93.5%, 상용 단독 대비 약 52% 절감). 보류는 소진(`consumed`)이고 `build --check`는 이 표시를 차이로 보지 않는다. [개발용 결과](docs/evals/2026-11-25_dataset-v2-dev-results.md), [보류 검증 결과](docs/evals/2026-11-25_dataset-v2-holdout-results.md).

### 변경

- **README 개편** (2026-12-01): 가운데 정렬한 머리말, 메인 화면 스크린샷, 핵심 결과 표, 기능 요약, 구조 그림, 검증 방법. 스크린샷은 평가 때 저장한 실제 응답을 재생해 찍었다.
- **웹 화면 디자인** (2026-11-28): Vercel Geist 방식을 참고한 검정 바탕의 단순한 디자인. 기본 테마를 **다크**로 바꾸고(이전에는 OS 설정), Geist와 Pretendard 글꼴을 함께 담고, 키 입력을 상단 바로 옮겼다. 답 타이핑, 숫자 카운트업, 배경 애니메이션은 없앴다.
- 인젝션 규칙 기본값이 `v2`이다(`GUARD_INJECTION_RULES=v1`로 이전 동작).
- `ROUTER_PROMOTE_THRESHOLD`의 기본값을 0.7에서 **0.51**로 바꿨다(2026-11-26). v2 보류 데이터에서 검증한 값이고 정책 v2a에서만 의미가 있다.
- 기본 판정 정책을 v1에서 **v2a**로 바꿨다(2026-11-03). v1은 `ROUTER_POLICY=v1`로 재현할 수 있다.
- 모든 오류 응답을 OpenAI 오류 형식 `{"error": {message, type, param, code}}`로 통일했다(401, 404, 405, 422, 500 포함).
- 저장소를 `code/backend`와 `code/frontend`로 나눴다.
- 웹 화면을 `/`에서 서빙한다. 환경변수는 `WEB_UI_ENABLED`이다. 이전의 `/demo`와 `DEMO_UI_ENABLED`는 별칭 없이 제거되었다.
- 문서 문체를 "~이다/~한다"로 통일했다.
- README를 80줄 안팎으로 줄였다. 라우팅 모드, 웹 화면, 응답 헤더 전체, 오류 형식 등 세부 내용은 모듈별 README와 `docs/architecture.md`로 옮겼다.

### 수정

- 로컬 모델 서버의 기본 주소를 `localhost`에서 `127.0.0.1`로 바꿨다(2026-12-10). `localhost`는 IPv6를 먼저 시도해 호출마다 약 0.25초가 더 들었다([기록](docs/troubleshooting/2026-12-10_localhost로-부르면-호출마다-0.25초.md)). `.env`에 `localhost`를 적었다면 직접 바꾼다.
- 모델과 판정기를 부를 때마다 인증서 묶음을 다시 읽어 이벤트 루프가 멈추던 문제를 고쳤다(2026-12-10, Windows 약 0.2초·컨테이너 5 ms/호출, [기록](docs/troubleshooting/2026-12-10_모델을-부를-때마다-인증서를-다시-읽었다.md)). 부하 시험에 실제 HTTP 코드를 지나는 `--upstream http`와 실패·무응답 비율을 더했다.
- 부하가 걸리면 SQLite trace가 `database is locked`로 몇 건씩 빠지던 문제를 고쳤다(2026-12-10). Linux 컨테이너의 부하 시험에서 찾았고, 프로세스 안의 쓰기를 줄 세운다([기록](docs/troubleshooting/2026-12-10_부하에서-SQLite-trace가-database-is-locked로-빠진다.md)). 부하 시험에는 이미 있는 데이터베이스를 쓰는 `--database-url`을 더했다.
- 빈 PostgreSQL에 worker 여러 개가 동시에 뜨면 테이블 생성이 부딪혀 하나가 죽던 문제를 고쳤다(2026-12-10). 부하 시험에 PostgreSQL·worker 수 옵션을 더해 찾았다([기록](docs/evals/2026-12-10_load-test.md)).
- 클라이언트가 보낸 요청 ID를 trace 키로 쓰던 결함을 고쳤다. 서버가 항상 새 ID를 만들고 클라이언트 값은 상관관계용으로만 기록한다.
- 프롬프트를 그대로 따라 말하는 응답과 선택지를 나열하는 얼버무림이 정답으로 채점되던 구멍을 닫았다.
- 설정 검증 오류가 `.env`의 API 키를 그대로 출력하던 문제를 고쳤다.
- 리포트가 모델 엔드포인트의 계정·워크스페이스 ID를 그대로 보여 주던 문제를 고쳤다.
- 모델 호출이 실패하면 질문을 따라 말하는 가짜 응답이 HTTP 200으로 나가던 문제를 고쳤다(아래 "제거").
- 웹 화면의 한국어 오류 메시지 네 개가 깨진 글자로 저장돼 있던 문제를 고쳤다(2026-11-26).
- 방어용 시스템 프롬프트나 이전 답의 문구 때문에 평범한 요청이 인젝션으로 차단되던 문제를 고쳤다. 인젝션 검사는 기본적으로 사용자 메시지만 본다(`GUARD_INJECTION_ROLES`).
- 출력 가드가 답의 예제 주소(`example.com` 등)를 가려 코드를 깨뜨리던 문제를 고쳤다.

### 제거

- 운영 응답의 대체 수단으로 쓰이던 mock fallback.
- 과거 대회 제출용 문서와 대화 기록(`docs/contest/`, `docs/ai-log/`).

# 문서 색인

| 문서 | 내용 |
|---|---|
| [product.md](product.md) | 이 서비스가 무엇을 제공하는지: 기능 요구사항(FR-1~17)과 구현 상태, 범위 밖, 성공 기준, 용어 |
| [retrospective.md](retrospective.md) | 회고 초안: 만든 것, 측정에서 알게 된 것, 틀렸던 것, 확인하지 못한 것 |
| [architecture.md](architecture.md) | 요청 흐름, 구성 요소, trace 스키마, 평가 설계, **결정 기록 표**(날짜순, 근거 포함) |
| [api-pricing-2026-10.md](api-pricing-2026-10.md) | 소형·상용 모델과 판정기를 고르기 위한 2026년 10월 API 가격 비교와 권장 조합 |
| [prompts/llm-judge.md](prompts/llm-judge.md) | 대화 모델에게 판정을 묻는 프롬프트의 버전 |
| [prompts/router-policy.md](prompts/router-policy.md) | 판정 정책 문구의 모든 버전(v1, v2a, v2b), 바꾼 이유, 검증 규칙, 기본 정책 결정 |
| [prompts/output-safety-policy.md](prompts/output-safety-policy.md) | 유해한 답 판정의 정책 문구 버전과 바꾼 이유 |
| [prompts/rag-context.md](prompts/rag-context.md) | 문서 조각을 질문에 붙이는 프롬프트 |

## 평가 보고서 (`evals/`)

| 보고서 | 내용 |
|---|---|
| [2026-10-13_qwen-first-run.md](evals/2026-10-13_qwen-first-run.md) | 첫 실측: Qwen + Jev, 80문항. 소형 모델 91%, 상용 97.5%, 임계값별 비교 |
| [2026-10-13_gateway-live-run.md](evals/2026-10-13_gateway-live-run.md) | 게이트웨이 서버를 실제 모델로 켜서 확인, 발견한 문제와 수정, 웹 화면과 장애 대체 재확인 |
| [2026-10-19_policy-v2.md](evals/2026-10-19_policy-v2.md) | 판정 정책 v2 검증: 개발용 80문항 + 동결한 보류 60문항, 사전 등록한 규칙과 그 허점 |
| [2026-11-25_threshold-recommendation.md](evals/2026-11-25_threshold-recommendation.md) | 목표 정확도에서 임계값 고르기(`recommend`): 선정 규칙, v2a·v1 결과, 80문항으로는 95%를 보장할 수 없다는 계산 |
| [2026-11-25_dataset-v2.md](evals/2026-11-25_dataset-v2.md) | 평가 데이터셋 v2(개발용 600 + 보류 400): 구성, 생성 문항 검증, 한계, **수집 전에 고정한 사전 등록** |
| [2026-11-25_dataset-v2-dev-results.md](evals/2026-11-25_dataset-v2-dev-results.md) | v2 개발용 600문항 실측: 상용 99.0%·소형 90.7%, 목표별 선택 τ(95%→0.77, 92·90%→0.51), 상용 오답 6개 참조 감사 |
| [2026-11-25_dataset-v2-holdout-results.md](evals/2026-11-25_dataset-v2-holdout-results.md) | v2 보류 400문항 검증: 95% 후보(0.77) **불합격**, 92·90% 후보(0.51) 통과·절감 약 52%, 보류 소진, 다음 선택지 |
| [2026-11-26_guard-v1.md](evals/2026-11-26_guard-v1.md) | 입력 가드 평가(사전 등록과 결과): 공개 데이터와 자체 데이터, 규칙·분류기 탐지율과 오탐률, 과적합, 채택 |
| [2026-11-26_llm-judge.md](evals/2026-11-26_llm-judge.md) | 대화 모델 판정기 비교(사전 등록과 결과): 확률이 5개 값에 몰림, AUC 0.708, 90% 목표에서만 규칙상 대체 후보 |
| [2026-11-26_router-classifier.md](evals/2026-11-26_router-classifier.md) | 라우팅 판정기 비교(사전 등록과 결과): Jev, TF-IDF, DistilBERT, LLM 단독 대비 비용·지연·정확도 |
| [2026-12-10_external-routers.md](evals/2026-12-10_external-routers.md) | RouteLLM·LiteLLM과 같은 문항으로 직접 비교 |
| [2026-12-12_external-gateways.md](evals/2026-12-12_external-gateways.md) | LiteLLM 프록시와 같은 부하·모델 장애·입력 가드 프롬프트로 직접 비교 |
| [2026-12-13_label-ai-review.md](evals/2026-12-13_label-ai-review.md) | 평가 라벨 100건을 AI가 다시 검토(사람 검토 아님): 정답 99건 맞음, 난이도 일치 61% |
| [2026-12-10_live-streaming.md](evals/2026-12-10_live-streaming.md) | 모델이 쓰는 대로 보내는 스트리밍의 첫 글자 지연과 대가 |
| [2026-12-10_local-small-model.md](evals/2026-12-10_local-small-model.md) | 소형 모델을 이 PC에서 직접 서빙(Transformers, vLLM): 정확도, 지연, 동시 요청 |
| [2026-12-10_output-safety.md](evals/2026-12-10_output-safety.md) | 답이 유해한지 판정하는 출력 가드: 탐지율·오탐률, 우회 시험, 한국어 확인 |
| [2026-12-10_rag.md](evals/2026-12-10_rag.md) | 문서 검색(RAG): 검색 적중률, 답의 근거, 조각에 심은 지시 |
| [2026-12-10_load-test.md](evals/2026-12-10_load-test.md) | 동시 부하: Windows와 Linux 컨테이너, SQLite와 PostgreSQL, worker 수 |
| [2026-12-10_latency-recheck.md](evals/2026-12-10_latency-recheck.md) | TLS 수정 뒤 실제 모델로 다시 잰 지연: 라우팅, 스트리밍, 유해 답 판정 |

## 트러블슈팅 기록 (`troubleshooting/`)

증상 → 원인 → 시도한 것 → 해결 → 배운 점 형식이다. 파일명은 `YYYY-MM-DD_제목.md`이다.

- [요청 ID 충돌](troubleshooting/2026-10-13_request-id-충돌.md)
- [채점 에코 통과](troubleshooting/2026-10-13_채점-에코-통과.md)
- [설정 오류에 키 노출](troubleshooting/2026-10-13_설정-오류에-키-노출.md)
- [fallback 가짜 응답이 200으로 나간다](troubleshooting/2026-10-13_fallback-가짜-응답이-200으로-나간다.md)
- [웹 오류 메시지 글자 깨짐](troubleshooting/2026-11-26_웹-오류-메시지-글자-깨짐.md)
- [시스템 프롬프트가 인젝션으로 차단](troubleshooting/2026-11-26_시스템-프롬프트가-인젝션으로-차단.md)
- [대시보드 테스트 간헐 실패](troubleshooting/2026-12-10_대시보드-테스트-간헐-실패.md)
- [유해 판정기가 구조 흉내와 긴 글에 풀림](troubleshooting/2026-12-10_유해-판정기가-구조-흉내와-긴-글에-풀린다.md)
- [빈 PostgreSQL에 worker가 동시에 뜨면 하나가 죽음](troubleshooting/2026-12-10_빈-PostgreSQL에-worker가-동시에-뜨면-하나가-죽는다.md)
- [부하에서 SQLite trace가 빠짐](troubleshooting/2026-12-10_부하에서-SQLite-trace가-database-is-locked로-빠진다.md)
- [모델을 부를 때마다 인증서를 다시 읽음](troubleshooting/2026-12-10_모델을-부를-때마다-인증서를-다시-읽었다.md)
- [localhost로 부르면 호출마다 0.25초](troubleshooting/2026-12-10_localhost로-부르면-호출마다-0.25초.md)
- [LiteLLM이 공격을 하나도 못 잡은 것은 깨진 설치 때문](troubleshooting/2026-12-12_LiteLLM이-공격을-하나도-못-잡은-것은-깨진-설치-때문이었다.md)

## 코드 옆의 문서

- [평가 도구 사용법과 실측 절차](../code/backend/evals/README.md), [데이터셋 설명](../code/backend/evals/datasets/README.md)
- 모듈별 안내: [gateway](../code/backend/gateway/README.md), [router](../code/backend/router/README.md), [providers](../code/backend/providers/README.md), [guards](../code/backend/guards/README.md)
- 개발 안내: [백엔드](../code/backend/README.md), [프런트엔드](../code/frontend/README.md)

## 문서 규칙

- 한국어로 쓰고 "~이다/~한다" 체를 쓴다.
- 측정 결과에는 표본 크기, 라벨 상태, 확인하지 못한 것을 함께 적는다.
- 구조나 기술 선택을 바꾸면 [architecture.md](architecture.md)의 결정 기록 표에 한 줄을 추가한다. 자세한 규칙은 [CONTRIBUTING.md](../CONTRIBUTING.md)에 있다.

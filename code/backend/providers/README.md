# providers

모델과 판정기의 공통 인터페이스. 파이프라인은 어떤 구현인지 모르고, 설정으로 바꿔 끼운다.

| 파일 | 하는 일 |
|---|---|
| `base.py` | 생성 모델 인터페이스(`Provider`, 스트리밍을 할 수 있으면 `StreamingProvider`: `stream()`이 `StreamDelta`들과 마지막 `StreamDone`을 낸다)와 오류(`ProviderError`) |
| `openai_compat.py` | OpenAI 호환 `/chat/completions` 서버(OpenAI, 호스팅 API, vLLM·Ollama) |
| `mock.py` | 오프라인 가짜 모델(기본값, 장애 주입) |
| `decision.py` | 판정기 인터페이스(`DecisionProvider`)와 답 검증 |
| `jev.py` | Jev(TypeSafe) 판정 API |
| `classifier_decision.py` | 로컬 파인튜닝 분류기를 판정기로([classifiers](../classifiers/README.md)) |
| `llm_judge.py` | 대화 모델에게 JSON 판정을 요청(비교용) |
| `mock_decision.py` | 오프라인 가짜 판정기(기본값) |
| `registry.py` | 라우트별 provider와 장애 시 대체 순서 |
| `breaker.py` | 연속 실패한 상류를 잠시 뒤로 미루는 circuit breaker([동작](../gateway/README.md#장애-대체와-circuit-breaker)) |

- 생성 모델은 `SMALL_PROVIDER` / `FRONTIER_PROVIDER`, 판정기는 `JUDGE_PROVIDER`로 켠다. 기본은 모두 mock이라 키가 있어도 외부 호출이 없다.
- 판정기는 선택지가 정해진 판정에만 쓴다. 글쓰기·깊은 추론은 생성 모델의 몫이다.
- Anthropic·Google의 네이티브 API 어댑터는 없다. 소형 모델의 직접 서빙은 `openai_compat`이 받는 형식이다. 2026-12-10에 Transformers로 만든 로컬 서버(`scripts/slm_server.py`)와 vLLM 0.35.0(`compose.vllm.yaml`)을 연결해 확인했다.

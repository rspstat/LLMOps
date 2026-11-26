# classifiers

작은 모델을 파인튜닝해서 두 가지 판정에 쓴다. 외부 호출과 판정 비용이 없다.

| 판정 | 질문 | 붙이는 곳 |
|---|---|---|
| 가드 | 프롬프트 인젝션·탈옥인가 | 입력 규칙을 통과한 요청을 한 번 더 검사(`GUARD_CLASSIFIER_DIR`) |
| 라우터 | 소형 모델이 이 질문에 맞게 답할 수 있는가 | Jev 대신 판정기로(`JUDGE_PROVIDER=classifier`) |

## 준비

학습·추론 의존성(PyTorch CUDA 빌드 약 3GB, transformers, scikit-learn)은 선택 그룹이다. 게이트웨이만 쓰면 설치하지 않는다.

```bash
cd code/backend
uv sync --group train
uv run python -m scripts.guard_data.fetch_public                  # 공개 데이터(Apache-2.0)를 data/raw/ 로
uv run --group train python -m classifiers.guard_experiment       # 가드 분류기 학습과 개발용 교차 검증
uv run --group train python -m classifiers.router_experiment      # 라우팅 분류기 (평가 캐시가 있어야 함)
```

- 기반 모델은 `distilbert/distilbert-base-multilingual-cased`(1.35억 파라미터, Apache-2.0)이고 리비전을 코드에 고정했다. 첫 실행 때 내려받는다.
- 결과 모델은 `checkpoints/`(gitignore)에 safetensors와 `classifier.json`(임계값, 학습 데이터 구성)으로 저장한다. 레포에는 가중치를 넣지 않는다.
- 비교 기준선인 TF-IDF 모델은 joblib(pickle)으로 저장한다. **직접 학습한 파일만 불러온다**(남이 준 파일은 코드를 실행할 수 있다). `GUARD_CLASSIFIER_DIR`이나 `ROUTER_CLASSIFIER_DIR`에 TF-IDF 폴더를 지정해도 된다.
- 라우팅 비교에서는 TF-IDF가 DistilBERT보다 나았다([측정](../../../docs/evals/2026-11-26_router-classifier.md)). 예를 들어 `ROUTER_CLASSIFIER_DIR=checkpoints/router-tfidf`, `ROUTER_PROMOTE_THRESHOLD=0.561`(92% 목표, 그 데이터에서만 의미가 있는 값).
- 라우팅 분류기의 학습 라벨은 평가 캐시에 저장된 소형 모델 응답을 채점해서 만든다. 캐시는 실호출로만 만들 수 있고 레포에 없다.

## 설정

| 설정 | 기본 | 의미 |
|---|---|---|
| `GUARD_CLASSIFIER_DIR` | 비어 있음(끔) | 가드 분류기 폴더 |
| `GUARD_CLASSIFIER_THRESHOLD` | 모델에 저장된 값 | 이 점수 이상이면 차단 |
| `JUDGE_PROVIDER=classifier` | - | 라우팅 판정기를 분류기로 |
| `ROUTER_CLASSIFIER_DIR` | `checkpoints/router-distilbert` | 라우팅 분류기 폴더 |

- 가드 분류기가 실패하면 규칙의 판정을 그대로 쓰고 trace에 남긴다. 설정한 폴더가 없으면 서버가 시작할 때 실패한다.
- 라우팅 임계값(`ROUTER_PROMOTE_THRESHOLD`)은 판정기마다 다르다. Jev에서 고른 0.51은 분류기에 맞지 않는다. `evals.run recommend`로 다시 고른다.

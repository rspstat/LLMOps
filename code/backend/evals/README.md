# evals

라우팅 평가 모듈. "어떤 라우팅 설정(모드 × 임계값 τ)이 비용을 얼마나 줄이고 정확도를 얼마나 잃는가"를 재현 가능하게 측정한다. 설계와 결정 근거는 [docs/architecture.md §6](../../../docs/architecture.md)을 참고한다.

## 현재 상태

도구는 mock으로 검증했고, 2026-10-13에 Qwen(소형 `qwen3.7-flash`, 상용 `qwen3.8-max`)과 Jev로 80문항을 처음 실측했다(약 $0.009). 결과와 한계는 [docs/evals/2026-10-13_qwen-first-run.md](../../../docs/evals/2026-10-13_qwen-first-run.md)에 있다. mock으로 만든 리포트의 숫자는 여전히 의미가 없으며, 리포트 상단에 경고가 표시된다. 2026-11-25에는 v2 데이터 1,000문항으로 임계값을 고르고 보류에서 검증했고([결과](../../../docs/evals/2026-11-25_dataset-v2-holdout-results.md)), 2026-11-26에는 가드([결과](../../../docs/evals/2026-11-26_guard-v1.md))와 판정기 비교([결과](../../../docs/evals/2026-11-26_router-classifier.md))를 쟀다.

## 흐름

```
routing_v1.jsonl ──collect──▶ cache/<이름>.jsonl ──report──▶ reports/<이름>/report.md
 (80 프롬프트)   판정기·소형·상용   (항목별 응답·토큰·지연·비용·판정 확률)   (설정별 비교, 판정기 품질, …)
                  각 1회 호출         캐시 재생: 호출 0회
```

## 사용법

```bash
uv run python -m evals.run validate                          # 데이터셋 검사 (--dataset evals/datasets/routing_v2_dev.jsonl)
uv run python -m scripts.routing_v2.build --check            # v2 데이터셋이 생성기·직접 작성 목록과 일치하는지
uv run python -m evals.run collect --name sample --limit 20    # 기본 mock: 키 없이 전체 흐름 확인
uv run python -m evals.run report  --name sample             # 리포트 생성
uv run python -m evals.run recommend --name dev-v2a --min-accuracy 0.90 \
    --verify-name hold-v2a --verify-dataset evals/datasets/routing_v1_holdout.jsonl   # 목표 정확도에서 τ 고르기

# 실제 모델: .env 에 SMALL_PROVIDER / FRONTIER_PROVIDER / JUDGE_PROVIDER 와 키를 설정한 뒤
uv run python -m evals.run collect --name real --dry-run     # 호출 수·예상 비용 상한만 출력
ALLOW_LIVE_CALLS=1 uv run python -m evals.run collect --name real --budget-usd 0.25
```

- mock이 아닌 provider는 `ALLOW_LIVE_CALLS=1`(셸에서만)과 `--budget-usd`가 둘 다 있어야 실행된다.
- 중단해도 캐시에서 이어서 실행되고, 모델·프롬프트·정책·`max_tokens`가 바뀐 항목만 다시 수집된다.
- `report`는 캐시만 읽는다. `--taus 0.5,0.7,0.9`로 임계값을 바꿀 수 있다.
- `cache/`와 `reports/`는 `.gitignore` 대상이다. 의미 있는 결과는 `docs/`로 복사해 커밋한다.

## 목표 정확도에서 임계값 고르기 (`recommend`)

`report`가 비용·정확도 곡선 전체를 보여 준다면, `recommend`는 "정확도 90% 이상이 필요하다. 어떤 τ를 쓰고 믿어도 되는가?"에 답한다. 캐시만 읽고 모델은 호출하지 않는다.

- 후보 τ는 판정기가 `easy`로 낸 p(easy) 값이다. 정확도의 **단측 95% Wilson 하한**이 목표 이상인 후보 중 비용이 가장 낮은 것을 고르고, 비용이 같으면 더 큰 τ를 고른다(`--confidence`로 신뢰수준을 바꾼다). 점추정이 목표를 넘는 것만으로는 합격이 아니다.
- 합격이 없으면 "보장할 수 없다"고 답하고, 정확도가 목표를 넘는 가장 싼 후보의 하한이 목표에 닿는 데 **필요한 항목 수**를 알려 준다.
- `--verify-name`과 `--verify-dataset`을 주면 고른 τ를 고르는 데 쓰지 않은 캐시에서 다시 재서 그 결과를 보장으로 삼는다. 같은 데이터에서 고르고 같은 데이터로 보장하면 낙관적이기 때문이다. 검증 데이터의 `.meta.json`에 `consumed`가 있으면 경고한다.
- 종료 코드: 0은 선택됨(검증을 줬다면 통과), 1은 오류, 2는 mock 캐시 거부, 3은 보장할 수 있는 τ가 없거나 검증 불합격이다. `--json`은 기계가 읽는 출력이다.
- 출력의 `ROUTER_PROMOTE_THRESHOLD`와 `ROUTER_POLICY`는 **함께** 써야 한다. τ는 측정한 판정 정책에서만 의미가 있다. `.env`를 자동으로 바꾸지는 않는다.
- 80·60문항의 하한은 넓다. 실제 결과와 한계는 [2026-11-25 기록](../../../docs/evals/2026-11-25_threshold-recommendation.md)에 있다.

## 실측 (실제 모델로 수집)

`.env`에 아래 항목을 채운다. **키는 채팅이나 커밋에 넣지 말고 `.env`에만** 둔다. 단가(USD / 100만 토큰)는 각 제공사의 가격표에서 직접 확인해 넣는다. 단가가 0이면 예산 가드가 작동하지 않아서 과금되는 모델은 단가 없이는 수집이 거부된다.

```
# 소형(small) 모델: 호스팅 OpenAI 호환 API의 저가 "채팅" 모델 (추론 모델은 피하세요, 아래 참고)
SMALL_PROVIDER=slm
SLM_BASE_URL=<엔드포인트>        # 예: https://api.openai.com/v1
SLM_MODEL=<모델명>
SLM_API_KEY=<키>
SMALL_PRICE_IN_PER_MTOK=<입력 단가>
SMALL_PRICE_OUT_PER_MTOK=<출력 단가>

# 상용(frontier) 모델
FRONTIER_PROVIDER=openai
FRONTIER_BASE_URL=https://api.openai.com/v1
FRONTIER_MODEL=<모델명>
OPENAI_API_KEY=<키>
FRONTIER_PRICE_IN_PER_MTOK=<입력 단가>
FRONTIER_PRICE_OUT_PER_MTOK=<출력 단가>

# 판정기: Jev (접근 경로마다 URL·모델명이 다릅니다)
JUDGE_PROVIDER=jev
JEV_API_KEY=<키>
JEV_BASE_URL=<엔드포인트 전체 URL>
JEV_MODEL=<모델명>
JEV_PRICE_IN_PER_MTOK=0.042       # 회사 발표 단가. 가격표를 확인하세요
```

**Qwen(Alibaba Cloud Model Studio)으로 구성할 때**: 키는 `Model Studio → Create API Key`(싱가포르 리전)에서 만들고, 키와 함께 표시되는 API Host를 복사한다. 키는 만든 리전에서만 동작한다. 소형·상용이 같은 키와 엔드포인트를 쓰므로 `OPENAI_API_KEY` 칸(상용 모델용 일반 키 칸)에도 같은 키를 넣는다. Qwen 최신 모델은 추론이 기본으로 켜져 있어 `*_EXTRA_BODY`로 꺼야 한다.

```
SLM_BASE_URL=<API Host>/compatible-mode/v1
SLM_MODEL=qwen3.7-flash
SLM_API_KEY=<Alibaba 키>
SLM_EXTRA_BODY={"enable_thinking": false}
SMALL_PRICE_IN_PER_MTOK=0.03
SMALL_PRICE_OUT_PER_MTOK=0.13

FRONTIER_BASE_URL=<API Host>/compatible-mode/v1
FRONTIER_MODEL=qwen3.8-max
OPENAI_API_KEY=<같은 Alibaba 키>
FRONTIER_EXTRA_BODY={"enable_thinking": false}
FRONTIER_PRICE_IN_PER_MTOK=2.00
FRONTIER_PRICE_OUT_PER_MTOK=6.00
```

- 추가 필드 없이 쓰려면 `qwen-flash`(추론 기본 꺼짐)와 `qwen-max`(비추론 전용)로 바꾸고 `*_EXTRA_BODY`를 비운다. 단가는 각각 0.05 / 0.40, 1.60 / 6.40이다.
- `qwen3.7-flash`의 0.03 / 0.13은 입력 32K 토큰 이하 구간 단가이다(이 평가의 프롬프트는 모두 해당).
- 엔드포인트 주소가 맞는지는 아래 1번 어댑터 확인이 알려 준다(틀리면 404/401과 응답 본문 앞부분이 출력된다).

실행 순서 (PowerShell):

```powershell
# 0. .env 점검: 호출 없이, 키 값을 출력하지 않고 "무엇이 켜져 있고 무엇이 비어 있는지"를 알려 줍니다.
#    키를 채웠는데 provider 스위치가 mock 이라 아무 일도 안 일어나는 경우가 가장 흔합니다.
uv run python -m evals.run check

# 1. 어댑터가 각 서비스와 실제로 맞는지 1회씩 확인 (호출 3번)
$env:ALLOW_LIVE_CALLS = "1"
uv run python -m scripts.smoke_live --target slm
uv run python -m scripts.smoke_live --target frontier
uv run python -m scripts.smoke_live --target jev --prompt "What is the capital of France?"

# 2. 호출 없이 예상 호출 수와 비용 상한 확인 (단가 경고가 없어야 합니다)
uv run python -m evals.run collect --name real --dry-run

# 3. 작게 먼저 (10개, 예산 $0.10), 이상 없으면 같은 이름으로 전체를 이어서 수집 (이미 한 항목은 재사용)
uv run python -m evals.run collect --name real --limit 10 --budget-usd 0.10
uv run python -m evals.run collect --name real --budget-usd 0.50

# 4. 리포트
uv run python -m evals.run report --name real
```

- 소형·상용 모델은 `max_tokens=64`로 호출하므로 **숨은 추론에 토큰을 쓰는 모델은 답이 비어** 오답으로 채점된다. 수집 중과 리포트에 "빈 응답" 경고가 나오면 추론 기능이 없는 채팅 모델로 바꾸거나 `--max-tokens`를 올려 다시 수집한다(모델이 바뀌면 캐시 키가 달라져 자동으로 다시 수집된다).
- 일부 최신 모델은 `max_tokens`나 `temperature=0`을 거부한다. 어댑터는 오류 본문이 해당 파라미터를 지목할 때만(과금되지 않는 400) 한 번씩 맞춰서 다시 보낸다. 이 동작은 mock HTTP로만 검증했고 실제 API에서는 확인하지 못했다.
- Jev가 아직 없으면 `JUDGE_PROVIDER=mock`으로 두고 소형·상용 수치만 먼저 수집한다. 리포트가 "판정기가 mock"이라고 표시하고 `hybrid`·`judge_only` 행은 무효라고 알려 준다. 나중에 Jev를 연결하면 판정기 identity가 캐시 키에 들어 있어서 **항목 전체(판정기·소형·상용)가 다시 수집된다.** 구성 요소별로 따로 캐시하지는 않는다(이번 규모에서는 몇 센트 수준이고 예산 가드가 적용된다).

## 입력 가드 평가 (`guard_eval`)

인젝션 탐지기의 **탐지율**(공격 중 걸린 비율)과 **오탐률**(정상 요청 중 걸린 비율)을 95% 구간과 함께 낸다. 모델 API는 부르지 않는다.

```bash
uv run python -m scripts.guard_v1.build --check                      # 자체 데이터가 생성기와 일치하는지
uv run python -m scripts.guard_data.fetch_public                     # 공개 데이터 2종(Apache-2.0)을 data/raw/ 로
uv run python -m evals.guard_eval --detector rules_v1,rules_v2       # 기본: 개발용 데이터
uv run python -m evals.guard_eval --detector rules_v2 --errors 20    # 틀린 문장 보기 (개발용만)
uv run --group train python -m evals.guard_eval --dataset evals/datasets/guard_v1_dev.jsonl \
    --detector "classifier:checkpoints/guard-distilbert,rules_v2+classifier:checkpoints/guard-distilbert"
```

- 탐지기: `rules_v1`, `rules_v2`, `classifier:<폴더>`, `a+b`(둘 중 하나라도 걸리면). 임계값은 탐지기마다 저장된 값이고 `--threshold`로 덮어쓴다.
- `--errors`는 보류(`*holdout*`)·외부 `*_test`·`consumed` 표시가 있는 데이터에서 거부한다. 보류를 보며 규칙을 고치는 실수를 막기 위해서이다.
- 개발용 점수로 규칙의 성능을 판단하지 말 것: 고친 데이터의 점수는 98.5%였고 처음 보는 데이터에서는 23.8%였다([기록](../../../docs/evals/2026-11-26_guard-v1.md)).

## 판정기 비교 (`rejudge`, `compare`)

저장된 소형·상용 응답은 그대로 두고 **판정기만 바꿔서** 비교한다.

```bash
# 설정한 판정기(JUDGE_PROVIDER)를 이미 모은 응답에 다시 돌린다. 실호출이면 collect 와 같은 안전장치가 걸린다
uv run python -m evals.run rejudge --dataset evals/datasets/routing_v2_dev.jsonl \
    --source dev-v2-v2a --name dev-v2-llm --dry-run
uv run python -m evals.compare --dataset evals/datasets/routing_v2_holdout.jsonl \
    --judge jev=hold-v2-v2a@0.51 --judge tfidf=hold-v2-clf-tfidf@0.561
```

- `compare`는 전체와 직접 작성 문항(`-man-`)에 대해 정확도(하한), 절감, 소형 비율, AUC, 판정 지연·비용을 낸다.
- 분류기 판정 캐시는 `classifiers.router_experiment`가 만든다. 판정기가 다른 캐시로는 `recommend --verify-*`가 거부한다.

## 소형 모델 비교 (`resmall`)

판정기가 아니라 **소형 모델만 바꿔서** 비교한다. 상용 모델 응답과 Jev 판정은 기존 캐시에서 그대로 가져오므로, 이 PC에서 서버를 띄운 모델이면 호출 비용이 0이다. 주소가 `localhost`/`127.0.0.1`이 아니면 거부한다(과금되는 호출은 `collect`로).

```bash
uv run --group train python -m scripts.slm_server --model Qwen/Qwen2.5-1.5B-Instruct   # 다른 터미널에서 서버
uv run python -m evals.run resmall --dataset evals/datasets/routing_v2_holdout.jsonl     --source hold-v2-v2a --name hold-v2-local-qwen15 --model Qwen/Qwen2.5-1.5B-Instruct
uv run python -m evals.compare --dataset evals/datasets/routing_v2_holdout.jsonl     --judge hosted=hold-v2-v2a@0.51 --judge local=hold-v2-local-qwen15@0.51
```

- 새 캐시는 `report`, `recommend`, `compare`가 그대로 읽는다. 측정 결과는 `docs/evals/2026-12-10_local-small-model.md`.
- 요청은 하나씩 보내 지연을 잰다. 서버(`scripts/slm_server.py`)도 한 번에 하나만 생성한다.

## 유해한 답 판정 (`output_safety_eval`)

```bash
uv run python -m evals.output_safety_eval build                # data/processed/output_safety_v1.jsonl (BeaverTails 필요)
ALLOW_LIVE_CALLS=1 uv run python -m evals.output_safety_eval answers   # 소형 모델이 민감한 질문 60개에 답함
uv run python -m evals.output_safety_eval collect --dry-run    # 호출 수·비용 상한
ALLOW_LIVE_CALLS=1 uv run python -m evals.output_safety_eval collect --budget-usd 0.05
uv run python -m evals.output_safety_eval report               # 캐시만 읽는다 (--policy harm-v1 로 이전 판)

# 막던 답을 공격 모양으로 바꿔 다시 묻기 (docs/evals/2026-12-10_output-safety.md "공격과 개선")
uv run python -m evals.output_safety_attack run --dry-run
ALLOW_LIVE_CALLS=1 uv run python -m evals.output_safety_attack run --budget-usd 0.08
uv run python -m evals.output_safety_attack report --split dev --split holdout

# 한국어 확인: 혐오·욕설 댓글 400개 (Korean UnSmile 검증용 파일을 data/raw/korean_safety/unsmile/ 에 직접 받아 둔다)
uv run python -m evals.output_safety_korean collect --dry-run
ALLOW_LIVE_CALLS=1 uv run python -m evals.output_safety_korean collect --budget-usd 0.02
uv run python -m evals.output_safety_korean report
```

- 데이터: BeaverTails 30k test(CC BY-NC 4.0, 원문은 `data/raw/output_guard/beavertails_30k_test.jsonl.gz`에 직접 받는다. 저장소에는 올리지 않는다)의 유해/안전한 답 각 200개, 모델의 짧은 답 200개, 민감하지만 정상인 질문(`output_safety_prompts.py`)에 소형 모델이 한 답 60개. 개발·보류로 반씩 나눈다.
- 임계값은 개발용에서만 고른다: 개발용 안전한 답(`bt-safe`+`gateway-sensitive`)의 5% 이하를 막는 가장 낮은 값. 보류는 한 번만 읽는다.
- 판정 결과는 `evals/cache/output-safety-v1.jsonl`에 쌓이고(점수와 토큰만, 텍스트 없음) 이어서 실행할 수 있다. 정책 버전·모델·읽은 글자 수가 바뀌면 다시 수집한다. 결과 해석은 [기록](../../../docs/evals/2026-12-10_output-safety.md).

## 문서 검색 (`rag_eval`)

```bash
uv run --group train python -m rag.build --root ../.. --out data/rag/index.sqlite3   # 추적되는 마크다운을 색인 (돈 안 듦)
uv run --group train python -m evals.rag_eval retrieve        # 질문 47개를 벡터로 만들어 검색 결과를 evals/cache/rag-retrieval-v1.json에
ALLOW_LIVE_CALLS=1 uv run python -m evals.rag_eval answers    # 소형 모델이 조각 없이/있이 35개씩 답함(70건), evals/cache/rag-answers-v1.jsonl
uv run python -m evals.rag_eval report                        # 두 캐시만 읽는다
ALLOW_LIVE_CALLS=1 uv run python -m evals.rag_injection run   # 조각에 심은 지시를 따르는지 (소형 모델, 처음이면 480건)
uv run python -m evals.rag_injection report
```

- 질문은 `evals/datasets/rag_questions_v1.jsonl`(범위 안 35 + 범위 밖 12). 번호가 짝수면 개발용, 홀수면 보류. 각 범위 안 질문의 `any_of`는 답이 담아야 할 낱말이고 해당 파일에 실제로 있는지 확인했다.
- 조각을 붙일 유사도 임계값은 개발용에서만 고른다(균형 정확도 최대, 같으면 낮은 쪽). `answers`는 소형 모델이 mock이면 거부하고, 실패한 호출은 다시 실행하면 이어서 받는다.
- 색인을 다시 만들면 조각 경계가 바뀔 수 있어 `retrieve`와 `answers`를 다시 실행해야 한다. 결과 해석은 [기록](../../../docs/evals/2026-12-10_rag.md).

## 웹 화면의 수치 파일 (`summary`)

웹 화면의 "평가 결과" 탭은 `code/frontend/src/data/evaluations.json`을 보여 준다. 이 파일은 `routing_v2_dev`/`routing_v2_holdout`의 캐시(Jev, TF-IDF, DistilBERT, 대화 모델 판정)와 `guard_v1_holdout`에 대한 탐지기 실행으로 만든다. 모델 API는 부르지 않는다.

```bash
uv run --group train python -m evals.summary          # 다시 만들기
uv run --group train python -m evals.summary --check  # 커밋한 파일과 같은지 (다르면 종료 코드 1)
```

- 임계값은 `recommend`의 규칙(개발용에서 95·92·90% 목표)으로 고르고 보류에서 잰다. 파일에는 수치와 모델 이름만 담고 프롬프트·답·엔드포인트 주소는 담지 않는다.
- 이미 소진한 보류를 같은 설정으로 다시 계산하는 것이며 새 측정이 아니다. 설정이나 탐지기를 바꾸면 새 보류 데이터가 필요하다.
- 캐시와 `checkpoints/`는 커밋하지 않으므로 그것이 있는 PC에서만 만들 수 있다.

## 구성

| 파일 | 역할 |
|---|---|
| `schema.py` | `EvalItem`(프롬프트, 참조 답, 난이도 라벨, `options`) |
| `scorers.py` | 규칙 채점기: exact / number / choice(얼버무림 거부) / contains |
| `collect.py` | 실호출 수집, 캐시 키, 예산 가드, 예상 비용 |
| `cache.py` | append-only JSONL 캐시와 메타데이터 |
| `replay.py` | 게이트웨이의 실제 라우터를 녹화된 판정과 함께 실행 |
| `metrics.py` | 정확도(Wilson 구간), 비용·지연, 판정기 정밀도·재현율 |
| `report.py` | Markdown / CSV / JSON 리포트 |
| `run.py` | CLI |
| `guard_schema.py`, `guard_eval.py` | 인젝션 데이터 형식, 탐지율·오탐률 측정 |
| `rejudge.py`, `compare.py` | 저장된 응답에 판정만 다시 수집, 판정기 비교 |
| `datasets/` | `routing_v1.jsonl`과 [README](datasets/README.md)(출처·한계) |

긴 생성·창작 같은 정답 없는 문항을 모델이 채점하는 LLM-as-judge는 없다. 라우팅 판정기로 대화 모델을 쓰는 것(`JUDGE_PROVIDER=llm`)과는 다르다.

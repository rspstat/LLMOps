<div align="center">

<img src="docs/images/logo.svg" width="72" height="72" alt="">

# LLMOps Gateway

**쉬운 요청은 값싼 모델로, 어려운 요청은 강한 모델로.**<br>
가드레일, 비용 인식 라우팅, 자동 평가를 갖춘 LLM 게이트웨이

![Python](https://img.shields.io/badge/Python-3.12-111111?style=flat-square&labelColor=111111&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-111111?style=flat-square&labelColor=111111&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-111111?style=flat-square&labelColor=111111&logo=react&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-111111?style=flat-square&labelColor=111111&logo=typescript&logoColor=white)
![PyTorch](https://img.shields.io/badge/PyTorch-111111?style=flat-square&labelColor=111111&logo=pytorch&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-111111?style=flat-square&labelColor=111111)

[핵심 결과](#핵심-결과) · [주요 기능](#주요-기능) · [구조](#구조) · [빠른 시작](#빠른-시작) · [검증 방법](#검증-방법) · [문서](#문서)

<br>

<img src="docs/images/intro-page.png" width="100%" alt="첫 화면: '모든 질문에 가장 비싼 모델이 필요하지는 않습니다'라는 제목 아래, 쉬운 질문이 입력 가드와 라우터를 거쳐 소형 모델로 가고 출력 가드를 지나 응답이 되는 흐름">

<sub>첫 화면의 흐름 애니메이션 한 장면. 화면을 클릭하면 요청 보내기로 넘어간다.</sub>

</div>

## 개요

OpenAI SDK의 `base_url`만 바꾸면 쓸 수 있는 LLM 중간 서버이다. 요청마다 **입력 가드 → 라우팅 → 모델 호출 → 출력 가드**를 거치고, 어떤 모델이 왜 답했는지와 **얼마를 아꼈는지**를 남긴다. 라우팅 설정은 감으로 정하지 않고, 함께 만든 평가 도구로 비용·지연·정확도를 측정해 정한다.

## 핵심 결과

처음 보는 평가 데이터(보류)에서 잰 값이다.

| 지표 | 결과 | 측정 조건 |
|---|---|---|
| **비용 절감** | 상용 모델만 썼을 때보다 **51.6%** | 라우팅 400문항, 규칙 + Jev(임계값 0.51) |
| **정확도** | **95.5%** (95% 신뢰 하한 93.5%) | 같은 조건. 상용만 98.5%, 소형만 90.0% |
| **지연 (p50)** | **967 ms** | 판정 시간 포함. 상용만 941 ms. 12-10에 다른 PC에서 80문항을 [다시 재면](docs/evals/2026-12-10_latency-recheck.md) 869 / 877 ms |
| **인젝션 탐지** | 기본 규칙 **23.8%**, 분류기 추가 시 **58.7%** | 공격 252개 |
| **정상 요청 오탐** | **0 / 320** | 위 두 가드 설정 모두 |
| **자동 테스트** | 백엔드 **1,434개**, 프런트엔드 **136개** | 외부 호출 없이 실행 |

> 평가 문항과 공격 문장은 AI가 작성한 합성 데이터이고 사람이 검토하지 않았다. Jev 판정기로 정확도 95%를 목표로 고른 설정은 보류에서 불합격했다. 자세한 조건은 [라우팅 검증](docs/evals/2026-11-25_dataset-v2-holdout-results.md)과 [가드 평가](docs/evals/2026-11-26_guard-v1.md)에 있다.

## 주요 기능

<table>
<tr>
<td width="50%" valign="top">
<b>비용 인식 라우팅</b><br>
코드 규칙으로 정해지지 않는 요청은 판정기가 "소형 모델로 충분한가"의 확률을 낸다. 임계값 이상일 때만 소형 모델을 쓰고, 판정기가 실패하면 규칙으로 대체한다.
</td>
<td width="50%" valign="top">
<b>입력·출력 가드</b><br>
영어·한국어 프롬프트 인젝션을 모델 호출 전에 차단한다. 개인정보와 비밀키는 가려서 모델에 보내고 답에서 복원하며, 답의 유출도 검사한다. 선택으로 답이 유해한지 Jev가 판정한다([기록](docs/evals/2026-12-10_output-safety.md)).
</td>
</tr>
<tr>
<td valign="top">
<b>장애 대체</b><br>
고른 모델이 실패하면 다른 경로의 실제 모델이 대신 답하고 그 사실을 알린다. 가짜 답으로 때우지 않으며, 모두 실패하면 502를 돌려준다. 계속 실패하는 모델은 잠시 뒤로 미뤄 요청마다 시간 제한을 기다리지 않는다.
</td>
<td valign="top">
<b>비용 통제</b><br>
하루·월 예산 상한에 닿으면 모델을 부르지 않고 거절한다. 클라이언트별 API 키와 분당 요청 한도를 지원한다.
</td>
</tr>
<tr>
<td valign="top">
<b>관측 가능성</b><br>
모든 단계의 판정·모델·토큰·비용·지연을 요청 ID로 기록한다(SQLite 또는 PostgreSQL). 라우팅 결정은 응답 헤더로도 읽을 수 있다.
</td>
<td valign="top">
<b>평가 도구</b><br>
한 번 모은 응답을 재생해 추가 비용 없이 설정을 비교한다. 목표 정확도를 신뢰 하한으로 만족하는 가장 싼 임계값을 추천한다.
</td>
</tr>
<tr>
<td valign="top">
<b>파인튜닝 분류기</b><br>
다국어 DistilBERT와 TF-IDF 분류기를 직접 학습해 라우팅 판정기와 인젝션 탐지기로 붙이고, 외부 판정 모델과 비교했다.
</td>
<td valign="top">
<b>OpenAI 호환 API</b><br>
<code>POST /v1/chat/completions</code>와 <code>stream</code>을 지원한다. 스트리밍은 기본이 답 전체를 검사한 뒤 조각으로 보내는 호환 방식이고, `STREAM_MODE=live`로 모델이 쓰는 대로 보낼 수 있다(첫 글자가 23~65% 빨라짐, [기록](docs/evals/2026-12-10_live-streaming.md)).
</td>
</tr>
</table>

### 웹 화면

접속하면 소개 화면이 먼저 뜨고, 클릭하거나 Enter를 누르면 "요청 보내기"로 넘어간다. 회원가입·로그인은 없다.

| 탭 | 보여 주는 것 |
|---|---|
| **요청 보내기** | 질문이 지나가는 단계, 답, 선택 사유와 확률, 토큰·비용·아낀 금액·지연, 게이트웨이의 응답 헤더 |
| **대시보드** | 지난 요청의 합계, 시간대별 요청·비용 그래프, 예산 사용량, 요청별 단계 기록 |
| **평가 결과** | 설정별 정확도·비용 비교, 임계값에 따른 곡선, 판정기 비교, 가드 탐지율 |

<div align="center">

<img src="docs/images/main-page.png" width="100%" alt="요청 보내기 화면: 질문이 입력 가드, 라우터, 모델, 출력 가드를 거치는 과정과 답, 선택 사유, 아낀 금액을 보여 준다">

<sub>요청 보내기 화면. 평가 때 저장해 둔 실제 응답(<code>qwen3.7-flash</code>, <code>qwen3.8-max</code>, 판정기 Jev)을 재생해 찍었다.</sub>

</div>

## 구조

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 36, "rankSpacing": 28}}}%%
flowchart TD
    A([요청]) --> IG[입력 가드]
    IG --> R{{라우터}}
    J[판정기] -.->|확률| R
    R -->|쉬움| S[소형 모델]
    R -->|어려움| F[상용 모델]
    S --> OG[출력 가드]
    F --> OG
    OG --> B([응답])
```

역할을 나눈다. 계산은 코드가, 선택지가 정해진 판정은 판정기(Jev, 파인튜닝 분류기, 대화 모델 중 선택)가, 쉬운 질의는 소형 모델이, 어려운 추론은 상용 모델이 맡는다([설계 원칙](docs/architecture.md#역할-분리)). 모든 단계는 trace로 남아 대시보드에 표시되고, 평가 도구로 고른 정책과 임계값이 라우터에 적용된다.

| 영역 | 사용 기술 |
|---|---|
| 백엔드 | Python 3.12, FastAPI, Pydantic v2, httpx, uv |
| 저장소 | SQLite(기본), PostgreSQL |
| 모델 | OpenAI 호환 API의 소형·상용 모델, 판정 전용 모델 Jev |
| 학습 | PyTorch, Transformers, scikit-learn |
| 프런트엔드 | React 19, TypeScript, Vite |
| 품질 | pytest, vitest, ruff |

## 빠른 시작

모든 모델의 기본값은 오프라인 mock이라 **API 키 없이** 실행해 볼 수 있다. [uv](https://docs.astral.sh/uv/)와 Node.js가 필요하다.

```bash
git clone https://github.com/rspstat/LLMOps.git
cd LLMOps/code/frontend
npm ci && npm run build        # 웹 화면 빌드 (건너뛰면 API만 동작)
cd ../backend
uv sync
cp .env.example .env           # GATEWAY_API_KEY 를 채운다
uv run uvicorn gateway.app:create_app --factory --port 8000
```

PowerShell에서는 `cp` 대신 `Copy-Item .env.example .env`를 쓴다. `http://localhost:8000/`에서 웹 화면이, `/v1/chat/completions`에서 API가 열린다. 실제 모델을 연결하는 방법은 [백엔드 안내](code/backend/README.md)와 `code/backend/.env.example`에 있다.

<details>
<summary><b>Docker로 실행</b></summary>

<br>

```bash
cp code/backend/.env.example code/backend/.env   # GATEWAY_API_KEY 에 임의의 긴 문자열을 채운다 (.env 는 커밋하지 않는다)
docker compose up --build
```

열리는 주소는 `http://localhost:8000`이고 이 PC에서만 접근할 수 있다. 이미지는 약 305MB이고 분류기(`train` 의존성과 가중치)가 없으며 PostgreSQL 드라이버는 있다. 2026-12-10에 Windows의 Docker Desktop(Engine 29.10.1)에서 빌드하고, 위 방법 그대로 띄워 화면·인증·가드·스트리밍·기록·재시작 뒤 기록 보존을 mock 모델로 확인했다(`.env.example`을 복사한 임시 파일 사용).

NVIDIA GPU가 있으면 소형 모델까지 직접 서빙할 수 있다: `docker compose -f compose.yaml -f compose.vllm.yaml up --build`. 소형 경로가 vLLM의 `Qwen2.5-1.5B-Instruct`로 간다(첫 실행에 이미지 약 9GB와 모델 약 3GB를 받고, 이 작은 모델은 호스팅 소형 모델보다 훨씬 못 맞힌다).

</details>

## API 사용

`base_url`과 `api_key`(= `GATEWAY_API_KEY`)만 바꾼다. `model` 값은 받아 주지만 라우터가 모델을 고른다.

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="<GATEWAY_API_KEY>")
raw = client.chat.completions.with_raw_response.create(
    model="auto", messages=[{"role": "user", "content": "What is 2+2?"}]
)
print(raw.parse().choices[0].message.content)
print(raw.headers["X-LLMOps-Route"], raw.headers["X-LLMOps-Cost-USD"])   # 라우팅 결정은 응답 헤더로 읽는다
```

<details>
<summary><b>curl 예시와 응답 헤더</b></summary>

<br>

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer $GATEWAY_API_KEY" -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Hello"}]}'
```

| 헤더 | 의미 |
|---|---|
| `X-LLMOps-Route` | 라우터가 고른 경로(`small` / `frontier`) |
| `X-LLMOps-Fallback` | 다른 모델이 대신 답했는지(`true` / `false`) |
| `X-LLMOps-Cost-USD` | 이 요청의 비용(판정 호출 포함) |
| `X-LLMOps-Baseline-Cost-USD` | 같은 답을 상용 모델 단가로만 계산한 값. 둘의 차이가 아낀 금액(추정치) |

나머지 헤더와 오류 형식은 [gateway 문서](code/backend/gateway/README.md)에 있다.

</details>

## 검증 방법

- **고르는 데이터와 확인하는 데이터를 분리했다.** 임계값은 개발용 600문항에서 고르고, 보류 400문항에서 한 번만 쟀다. 불합격한 목표(95%)도 그대로 기록했다.
- **합격 기준을 결과를 보기 전에 적었다.** 선택 규칙과 해석 규칙을 먼저 문서로 고정했다([사전 등록](docs/evals/2026-11-25_dataset-v2.md)).
- **과적합을 드러냈다.** 인젝션 규칙은 개발용에서 98.5%였지만 보류에서 23.8%였다. 보류가 없었다면 앞의 수치를 성능으로 믿었을 것이다.
- **실패를 기록했다.** 모델 장애 때 가짜 답이 성공으로 나가던 문제 같은 결함과 해결 과정을 [트러블슈팅](docs/troubleshooting/)에 남겼다.

## 프로젝트 구조

```text
code/
  backend/
    gateway/       FastAPI 앱, 처리 파이프라인, 인증, 예산, trace, 대시보드 집계
    guards/        입력·출력 가드, 개인정보 탐지
    router/        규칙·hybrid 라우터, 판정 정책
    providers/     모델과 판정기 어댑터
    classifiers/   분류기 학습
    evals/         평가 데이터셋, 수집·재생·추천 도구
    tests/
  frontend/        React 웹 화면
docs/              제품 정의, 설계와 결정, 평가 보고서, 트러블슈팅
```

## 로드맵

- [x] **0. 기반**: 레포 구조, 환경 변수, 게이트웨이 골격
- [x] **1. 한 줄 관통**: 입력 가드 → 라우터 → 모델 호출 → trace 저장
- [x] **2. 라우팅 엔진 v1**: 규칙 + Jev + 모델 2종, 신뢰도 기반 승격 (기본 판정 정책 v2a)
- [x] **3. 평가 v1**: 데이터셋, 비용·지연·정확도 리포트([첫 실측](docs/evals/2026-10-13_qwen-first-run.md): n=80, 라벨 검토 전). 이후 개발 600 + 보류 400문항으로 늘려 [검증](docs/evals/2026-11-25_dataset-v2-holdout-results.md)
- [x] **4. 가드 고도화**: 인젝션·개인정보 탐지, 공격 프롬프트 자동 생성, [방어율 측정](docs/evals/2026-11-26_guard-v1.md)
- [x] **5. 파인튜닝**: 라우팅·가드 분류기(다국어 DistilBERT, TF-IDF 기준선)
- [x] **6. 벤치마크**: LLM 단독 대 하이브리드, Jev 대 [파인튜닝 분류기](docs/evals/2026-11-26_router-classifier.md) 대 [LLM judge](docs/evals/2026-11-26_llm-judge.md). 기본 판정기는 Jev
- [x] **7. 마무리**: 대시보드 정리, [회고 초안](docs/retrospective.md)

로드맵 밖에서 웹 대시보드, 예산 상한, 평가 결과 화면을 추가했다. 모델이 만드는 대로 보내는 스트리밍은 선택 모드(`STREAM_MODE=live`)로 더했다. 소형 오픈소스 모델 직접 서빙은 Transformers와 vLLM으로 해 보았고([측정](docs/evals/2026-12-10_local-small-model.md)), 문서 검색(RAG)은 벡터 DB 없이 SQLite와 로컬 임베딩으로 최소한만 구현해 이 프로젝트 문서에 대한 질문으로 쟀다([측정](docs/evals/2026-12-10_rag.md)). 기존 도구와는 RouteLLM·LiteLLM의 라우팅 판정을 같은 문항으로([비교](docs/evals/2026-12-10_external-routers.md)), LiteLLM 프록시를 같은 부하·모델 장애·입력 가드 프롬프트로([비교](docs/evals/2026-12-12_external-gateways.md)) 직접 재었다.

## 문서

| 문서 | 내용 |
|---|---|
| [제품 정의](docs/product.md) | 기능 요구사항과 구현 상태, 범위 밖, 성공 기준 |
| [설계와 결정 기록](docs/architecture.md) | 요청 흐름, 구성 요소, 날짜별 결정과 근거 |
| [평가 보고서](docs/evals/) | 라우팅, 판정기, 가드의 측정 기록 |
| [회고](docs/retrospective.md) | 잘 된 것, 틀렸던 것, 확인하지 못한 것 |
| [문서 색인](docs/README.md) | 전체 문서 목록 |
| 모듈 안내 | [백엔드](code/backend/README.md) · [라우터](code/backend/router/README.md) · [평가 도구](code/backend/evals/README.md) · [웹 화면](code/frontend/README.md) |
| 기여와 보안 | [CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CHANGELOG](CHANGELOG.md) |

## 라이선스

[MIT License](LICENSE)

# 2026-12-10 · 빈 PostgreSQL에 worker 여러 개가 동시에 뜨면 하나가 죽었다

## 증상

부하 시험에 PostgreSQL과 `--workers 4`를 처음 붙이자, 기동 직후에 연결이 끊기고 서버 로그에 worker 하나의 오류가 남았다.

```
psycopg.errors.UniqueViolation: duplicate key value violates unique constraint "pg_type_typname_nsp_index"
DETAIL:  Key (typname, typnamespace)=(trace_events, 2200) already exists.
```

## 원인

저장소는 시작할 때 `CREATE TABLE IF NOT EXISTS`를 실행한다. PostgreSQL의 `IF NOT EXISTS`는 **동시에 실행하는 것까지 막아 주지 않는다**. 두 연결이 모두 "없다"고 본 뒤 같이 만들면, 늦은 쪽이 시스템 카탈로그의 중복 키 오류를 받는다. 빈 데이터베이스에 worker(또는 컨테이너) 여러 개를 처음 띄울 때만 난다. 한 번 만들어진 뒤에는 나지 않으므로 다시 띄우면 괜찮아 보인다.

## 시도한 것

| 단계 | 내용 | 결과 |
|---|---|---|
| 재현 | PostgreSQL + 4 worker 부하 시험 4회 | 4회 모두 오류 |
| 테스트로 고정 | 빈 테이블에 8개 스레드가 동시에 저장소를 만들기 | 고치기 전에 같은 오류로 실패 |
| 대안 검토 | 오류를 잡고 다시 시도 | **기각**: 어떤 오류를 삼킬지 정해야 하고, 인덱스 생성에도 같은 처리가 필요하다 |

## 해결

스키마를 만드는 트랜잭션의 맨 앞에서 `pg_advisory_xact_lock`을 잡는다(`gateway/trace_postgres.py`). 늦게 온 프로세스는 앞의 것이 커밋할 때까지 기다린 뒤 "이미 있음"을 본다. 잠금은 커밋과 함께 풀린다.

## 같이 보였지만 우리 문제가 아니었던 것

같은 시험에서 Windows의 4 worker 실행은 다른 이유로도 실패했다(기동 중 `listen()`의 `WinError 10022`, 한 worker가 응답을 멈춤). 게이트웨이 코드가 없는 작은 앱에서도 8회 중 4회 요청이 실패해 uvicorn의 Windows 다중 프로세스 문제로 판단했다([부하 시험](../evals/2026-12-10_load-test.md)). **증상이 비슷한 실패가 두 종류 섞여 있을 때는 로그의 예외로 나눠야 한다.** 처음에는 SQLite의 실패도 같은 원인일 것으로 생각했다.

## 배운 점

- "IF NOT EXISTS니까 몇 번 실행해도 안전하다"는 순서대로 실행할 때의 이야기다.
- 프로세스 하나로만 시험한 저장소는 여럿이 함께 시작하는 순간을 한 번도 겪지 않은 것이다.

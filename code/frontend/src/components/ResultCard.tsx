import { useEffect, useRef, type ReactNode } from "react";
import { CHAT_MAX_TOKENS } from "../api";
import {
  describeFailure,
  describeReason,
  formatCost,
  formatLatency,
  formatSaved,
  ROUTE_LABEL,
} from "../format";
import type { ChatFailure, ChatSuccess } from "../types";
import Gauge from "./Gauge";
import { AlertIcon } from "./Icons";
import Markdown from "./Markdown";
import { hasTrace } from "../trace";
import TracePanel from "./TracePanel";

function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="row">
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Skeleton() {
  return (
    <div className="skeleton" aria-hidden="true">
      <span className="bar-line w-70" />
      <span className="bar-line w-40" />
      <span className="bar-line w-90" />
      <span className="bar-line w-55" />
    </div>
  );
}

/** What a client of the API would read: the gateway's headers, folded away until asked for. */
function ResponseHeaders({ headers }: { headers: [string, string][] }) {
  return (
    <details className="response-headers">
      <summary>응답 헤더 보기</summary>
      <div className="table-wrap">
        <table className="plain">
          <caption className="sr-only">게이트웨이가 이 답에 붙여 보낸 헤더</caption>
          <tbody>
            {headers.map(([name, value]) => (
              <tr
                key={name}
                className={name === "x-llmops-fallback" && value === "true" ? "warn" : undefined}
              >
                <th scope="row">
                  <code>{name}</code>
                </th>
                <td>
                  <code>{value}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function Success({ outcome }: { outcome: ChatSuccess }) {
  const { info } = outcome;
  return (
    <>
      {info.outputGuard === "block" && !info.live ? (
        <p className="answer muted">(출력 가드가 답을 차단했습니다)</p>
      ) : outcome.content === "" ? (
        <p className="answer muted">
          {outcome.filtered ? "(출력 가드가 답을 차단했습니다)" : "(빈 답변)"}
        </p>
      ) : (
        <div className="answer rich">
          <Markdown text={outcome.content} />
        </div>
      )}
      {info.live && outcome.filtered && outcome.content !== "" && (
        <p className="truncated">
          출력 가드가 여기서 답을 끊었습니다. 그 전에 보낸 부분은 이미 도착했습니다.
        </p>
      )}
      {outcome.truncated && (
        <p className="truncated">답이 길이 제한({CHAT_MAX_TOKENS} 토큰)에서 잘렸습니다.</p>
      )}
      <div className="badges">
        {info.route && (
          <span className={`badge route-${info.route}`}>라우터 선택 · {ROUTE_LABEL[info.route]}</span>
        )}
        {info.fallback && (
          <span className="badge warn">
            <AlertIcon /> 장애로 다른 모델이 대신 답함
          </span>
        )}
        {info.piiMasked > 0 && (
          <span className="badge masked">개인정보 {info.piiMasked}개를 가리고 보냄 (답에서 복원)</span>
        )}
        {info.outputGuard === "mask" && (
          <span className="badge warn">
            <AlertIcon /> 답의 개인정보를 가림
          </span>
        )}
      </div>
      <dl>
        <Row name="사유">{describeReason(info.reason)}</Row>
        <Row name="p(easy)">
          {info.pEasy === null ? (
            <span className="muted">판정기를 거치지 않음 (규칙 모드이거나 규칙이 먼저 확정)</span>
          ) : (
            <Gauge value={info.pEasy} />
          )}
        </Row>
        <Row name="답한 모델">{outcome.model}</Row>
        <Row name="토큰">
          입력 {outcome.promptTokens} / 출력 {outcome.completionTokens}
        </Row>
        <Row name="비용">{formatCost(info.costUsd)}</Row>
        {info.baselineUsd !== null && info.costUsd !== null && (
          <Row name="아낀 금액">
            {formatSaved(info.baselineUsd - info.costUsd)}{" "}
            <span className="muted">(상용만 썼다면 {formatCost(info.baselineUsd)})</span>
          </Row>
        )}
        {info.live && outcome.firstTextMs != null && (
          <Row name="첫 글자">{formatLatency(outcome.firstTextMs)}</Row>
        )}
        <Row name="지연">{formatLatency(outcome.latencyMs)}</Row>
        <Row name="요청 ID">
          <code>{outcome.requestId ?? "-"}</code>
        </Row>
      </dl>
      {outcome.headers && outcome.headers.length > 0 && (
        <ResponseHeaders headers={outcome.headers} />
      )}
    </>
  );
}

function Failure({ outcome }: { outcome: ChatFailure }) {
  const explanation = describeFailure(outcome.code);
  return (
    <>
      <p className="answer error">
        {outcome.status === 0 ? "연결 실패" : `HTTP ${outcome.status}`} · {outcome.code}
      </p>
      <p className="error-message">{outcome.message}</p>
      {outcome.partial && (
        <div className="answer rich">
          <Markdown text={outcome.partial} />
        </div>
      )}
      {explanation && <p className="error-message muted">{explanation}</p>}
      <dl>
        {outcome.param && (
          <Row name="필드">
            <code>{outcome.param}</code>
          </Row>
        )}
        <Row name="지연">{formatLatency(outcome.latencyMs)}</Row>
        <Row name="요청 ID">
          <code>{outcome.requestId ?? "-"}</code>
        </Row>
      </dl>
    </>
  );
}

interface Props {
  apiKey: string; // used only to read this request's trace
  prompt: string | null;
  outcome: ChatSuccess | ChatFailure | null;
  pending: boolean;
  arriving: { prompt: string; text: string } | null; // the answer being received
}

/** Model output and error messages are untrusted: answers go through `Markdown` (no HTML, no
 *  images), everything else is plain text. Give this component a new `key` per request so that an
 *  opened trace does not carry over. */
export default function ResultCard({ apiKey, prompt, outcome, pending, arriving }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  // Follow the newest text, unless the reader has scrolled up to look at something.
  useEffect(() => {
    const box = scroller.current;
    if (box && arriving && box.scrollHeight - box.scrollTop - box.clientHeight < 120) {
      box.scrollTop = box.scrollHeight;
    }
  }, [arriving]);

  return (
    <section className="panel result" aria-labelledby="result-title" aria-live="polite" aria-busy={pending}>
      <h2 id="result-title">결과</h2>
      {/* scrolls on wide screens; focusable so that the keyboard can scroll it too */}
      <div ref={scroller} className="result-scroll" tabIndex={0} role="group" aria-labelledby="result-title">
        {pending && arriving ? (
          <div className="result-body">
            <p className="prompt-echo">{arriving.prompt}</p>
            <div className="answer rich">
              <Markdown text={arriving.text} />
            </div>
            <p className="hint">답을 받는 중…</p>
          </div>
        ) : pending ? (
          <Skeleton />
        ) : outcome === null || prompt === null ? (
          <p className="hint">질문을 보내면 게이트웨이가 무엇을 했는지 여기에 표시됩니다.</p>
        ) : (
          <div className={outcome.ok ? "result-body" : "result-body failed"}>
            <p className="prompt-echo">{prompt.trim() === "" ? "(공백 입력)" : prompt}</p>
            {outcome.ok ? <Success outcome={outcome} /> : <Failure outcome={outcome} />}
            {hasTrace(outcome) && outcome.requestId && apiKey !== "" && (
              <TracePanel apiKey={apiKey} requestId={outcome.requestId} />
            )}
          </div>
        )}
      </div>
    </section>
  );
}

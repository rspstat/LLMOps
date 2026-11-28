import { Fragment, useState } from "react";
import { blockReasonLabel, formatTime, type RecentRequest } from "../dashboard";
import { formatCost, formatLatency, formatPEasy, ROUTE_LABEL } from "../format";
import TracePanel from "./TracePanel";

interface Props {
  apiKey: string;
  requests: readonly RecentRequest[];
}

function Outcome({ request }: { request: RecentRequest }) {
  if (request.status === "answered") return <span className="pill ok">답변</span>;
  if (request.status === "failed") return <span className="pill bad">오류</span>;
  const reason = request.blockReason ? ` · ${blockReasonLabel(request.blockReason)}` : "";
  return <span className="pill held">차단{reason}</span>;
}

/** What else happened to a request, in words. */
function notes(request: RecentRequest): string {
  const parts: string[] = [];
  if (request.fallback) parts.push("대체 응답");
  if (request.piiMasked) parts.push("개인정보 가림");
  if (request.outputGuard === "mask") parts.push("답 일부 가림");
  if (request.outputGuard === "block") parts.push("답 차단");
  return parts.join(", ") || "-";
}

export default function RecentRequests({ apiKey, requests }: Props) {
  const [openId, setOpenId] = useState<string | null>(null);

  return (
    <section className="panel recent" aria-labelledby="recent-title">
      <h2 id="recent-title">최근 요청 {requests.length > 0 && `(${requests.length}건)`}</h2>
      {requests.length === 0 ? (
        <p className="hint">이 기간에 이 키로 보낸 요청이 없습니다.</p>
      ) : (
        <div className="table-wrap">
          <table className="plain">
            <caption>시각을 누르면 그 요청의 단계별 기록이 펼쳐집니다.</caption>
            <thead>
              <tr>
                <th scope="col">시각</th>
                <th scope="col">결과</th>
                <th scope="col">경로</th>
                <th scope="col">모델</th>
                <th scope="col">p(easy)</th>
                <th scope="col">비용</th>
                <th scope="col">처리 시간</th>
                <th scope="col">비고</th>
              </tr>
            </thead>
            <tbody>
              {requests.map((request) => {
                const open = request.requestId === openId;
                return (
                  <Fragment key={request.requestId}>
                    <tr>
                      <td>
                        <button
                          type="button"
                          className="disclose"
                          aria-expanded={open}
                          onClick={() => setOpenId(open ? null : request.requestId)}
                        >
                          {formatTime(request.createdAt)}
                        </button>
                      </td>
                      <td>
                        <Outcome request={request} />
                      </td>
                      <td>
                        {request.route ? (
                          <span className={`pill route-${request.route}`}>
                            {ROUTE_LABEL[request.route]}
                          </span>
                        ) : (
                          "-"
                        )}
                      </td>
                      <td>{request.model ?? "-"}</td>
                      <td>{formatPEasy(request.pEasy)}</td>
                      <td>{formatCost(request.costUsd)}</td>
                      <td>{formatLatency(request.latencyMs)}</td>
                      <td>{notes(request)}</td>
                    </tr>
                    {open && (
                      <tr className="detail">
                        <td colSpan={8}>
                          <TracePanel apiKey={apiKey} requestId={request.requestId} autoLoad />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

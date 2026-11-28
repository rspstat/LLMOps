import { useEffect, useState } from "react";
import { formatCost, formatLatency } from "../format";
import { describeStep, fetchTrace, stageLabel, type TraceResult } from "../trace";

interface Props {
  apiKey: string;
  requestId: string;
  autoLoad?: boolean; // load as soon as it appears, for callers that already asked with a button
}

/** The recorded stages of one request, loaded when asked for. */
export default function TracePanel({ apiKey, requestId, autoLoad = false }: Props) {
  const [result, setResult] = useState<TraceResult | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    setResult(await fetchTrace(apiKey, requestId));
    setLoading(false);
  }

  useEffect(() => {
    if (autoLoad) void load();
  }, []);

  if (result?.ok) {
    return (
      <div className="table-wrap trace">
        <table>
          <caption className="sr-only">이 요청이 지나간 단계의 기록</caption>
          <thead>
            <tr>
              <th scope="col">단계</th>
              <th scope="col">판정</th>
              <th scope="col">내용</th>
              <th scope="col">지연</th>
              <th scope="col">비용</th>
            </tr>
          </thead>
          <tbody>
            {result.steps.map((step) => (
              <tr key={step.seq}>
                <th scope="row">{stageLabel(step.stage)}</th>
                <td>{step.decision}</td>
                <td>{describeStep(step)}</td>
                <td>{step.latencyMs === null ? "-" : formatLatency(step.latencyMs)}</td>
                <td>{formatCost(step.costUsd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <div className="trace">
      <button type="button" className="chip" disabled={loading} onClick={() => void load()}>
        {loading ? "가져오는 중…" : "단계별 기록 보기"}
      </button>
      {result && <p className="hint">{result.message}</p>}
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { dollarTicks } from "../chart";
import {
  blockReasonLabel,
  bucketLabel,
  bucketTitle,
  budgetLevel,
  fetchDashboard,
  formatLimit,
  formatTime,
  PERIOD_LABEL,
  PERIODS,
  type BudgetPeriod,
  type Dashboard as Figures,
  type Period,
  type Totals,
} from "../dashboard";
import { formatCost, formatLatency, formatPercent, formatSaved } from "../format";
import ColumnChart from "./ColumnChart";
import RecentRequests from "./RecentRequests";

interface Props {
  active: boolean; // the tab is showing
  apiKey: string;
  reload: number; // changes when the figures are asked for from outside, e.g. Enter in the key field
}

const OUTCOME_SERIES = [
  { key: "small", label: "소형 선택" },
  { key: "frontier", label: "상용 선택" },
  { key: "blocked", label: "차단" },
  { key: "failed", label: "오류" },
];

const COST_SERIES = [
  { key: "small", label: "실제" },
  { key: "frontier", label: "상용만 썼다면" },
];

function Tiles({ totals }: { totals: Totals }) {
  const share = totals.answered > 0 ? formatPercent(totals.small / totals.answered) : "-";
  const latency = (ms: number | null) => (ms === null ? "-" : formatLatency(ms));
  const tiles: [name: string, value: string, tone: string][] = [
    ["요청", totals.requests.toLocaleString(), "neutral"],
    ["답변", totals.answered.toLocaleString(), "neutral"],
    ["차단 (가드)", totals.blocked.toLocaleString(), "warn"],
    ["오류", totals.failed.toLocaleString(), "error"],
    ["소형 선택 비율", share, "small"],
    ["대체 응답", totals.fallbacks.toLocaleString(), "warn"],
    ["처리 시간 p50", latency(totals.latencyP50Ms), "neutral"],
    ["처리 시간 p95", latency(totals.latencyP95Ms), "neutral"],
  ];
  return (
    <ul className="summary tiles" aria-label="기간 합계">
      {tiles.map(([name, value, tone]) => (
        <li key={name} data-tone={tone}>
          <span className="summary-value">{value}</span>
          <span className="summary-name">{name}</span>
        </li>
      ))}
    </ul>
  );
}

const BUDGET_NAME = { day: "오늘", month: "이번 달" } as const;

function Budget({ budget }: { budget: BudgetPeriod[] }) {
  const reached = budget.filter((b) => budgetLevel(b) === "reached");
  // The limit that keeps requests out the longest is the one to wait for.
  const until = reached.map((b) => b.resetsAt).sort((a, b) => Date.parse(b) - Date.parse(a))[0];
  return (
    <section className="panel budget" aria-labelledby="budget-title">
      <h2 id="budget-title">예산 (서버 전체, 모든 키)</h2>
      {budget.length === 0 ? (
        <p className="muted">
          설정한 예산 상한이 없습니다. <code>.env</code>의 <code>BUDGET_DAILY_USD</code>,{" "}
          <code>BUDGET_MONTHLY_USD</code>로 정합니다.
        </p>
      ) : (
        <ul>
          {budget.map((item) => {
            const share = item.spentUsd / item.limitUsd;
            const text = `${formatCost(item.spentUsd)} / ${formatLimit(item.limitUsd)}`;
            return (
              <li key={item.period} data-level={budgetLevel(item)}>
                <span className="budget-name">{BUDGET_NAME[item.period]}</span>
                <span
                  className="budget-track"
                  role="meter"
                  aria-label={`${BUDGET_NAME[item.period]} 예산 사용량`}
                  aria-valuemin={0}
                  aria-valuemax={item.limitUsd}
                  aria-valuenow={Math.min(item.spentUsd, item.limitUsd)}
                  aria-valuetext={`${text}, ${formatPercent(share)}`}
                >
                  <span className="budget-fill" style={{ width: `${Math.min(1, share) * 100}%` }} />
                </span>
                <span className="budget-figures">
                  {text} <span className="muted">({formatPercent(share)})</span>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {until && (
        <p className="dash-message budget-stop" role="status">
          한도에 닿아 새 요청을 거절하고 있습니다. {formatTime(until).slice(0, -3)}에 풀립니다.
        </p>
      )}
    </section>
  );
}

function Savings({ totals }: { totals: Totals }) {
  const comparable = totals.savedRate !== null;
  const tone = !comparable ? "empty" : totals.savedUsd >= 0 ? "positive" : "negative";
  return (
    <section className="savings" data-tone={tone} aria-labelledby="dash-savings">
      <div>
        <h2 id="dash-savings">아낀 금액</h2>
        <p className="savings-value">
          {comparable ? formatSaved(totals.savedUsd) : "-"}
          {totals.savedRate !== null && (
            <span className="savings-rate">{formatPercent(totals.savedRate)}</span>
          )}
        </p>
        <p className="muted savings-note">
          {comparable
            ? `비교 가능한 ${totals.compared.toLocaleString()}건 기준의 추정치입니다. 상용만 썼다면 ${formatSaved(totals.baselineUsd)}, 실제 ${formatSaved(totals.comparedCostUsd)}.`
            : "비교할 수 있는 요청이 없습니다. 상용 모델 단가(FRONTIER_PRICE_*)가 설정된 상태에서 답한 요청만 비교합니다."}
        </p>
      </div>
      <dl className="facts">
        <div>
          <dt>전체 지출 (판정 포함)</dt>
          <dd>{formatCost(totals.costUsd)}</dd>
        </div>
        <div>
          <dt>토큰 (입력 + 출력)</dt>
          <dd>
            {totals.promptTokens.toLocaleString()} + {totals.completionTokens.toLocaleString()}
          </dd>
        </div>
        <div>
          <dt>개인정보를 가린 요청</dt>
          <dd>{totals.piiMasked.toLocaleString()}</dd>
        </div>
        <div>
          <dt>출력 가드가 손댄 답</dt>
          <dd>{totals.outputFlagged.toLocaleString()}</dd>
        </div>
        <div>
          <dt>차단 사유</dt>
          <dd>
            {totals.blockedBy.length === 0
              ? "-"
              : totals.blockedBy
                  .map(([reason, count]) => `${blockReasonLabel(reason)} ${count}`)
                  .join(", ")}
          </dd>
        </div>
      </dl>
    </section>
  );
}

function Charts({ figures }: { figures: Figures }) {
  const { buckets, bucketSeconds } = figures;
  const columns = (values: (bucket: (typeof buckets)[number]) => number[]) =>
    buckets.map((bucket) => ({
      id: bucket.start,
      label: bucketLabel(bucket.start, bucketSeconds),
      title: bucketTitle(bucket.start, bucketSeconds),
      values: values(bucket),
    }));
  const unit = bucketSeconds < 86_400 ? "시간별" : "날짜별";
  return (
    <div className="charts">
      <ColumnChart
        title={`${unit} 요청`}
        mode="stacked"
        whole
        series={OUTCOME_SERIES}
        columns={columns((b) => [b.small, b.frontier, b.blocked, b.failed])}
        formatValue={(value) => value.toLocaleString()}
        formatTick={() => (value) => value.toLocaleString()}
      />
      <ColumnChart
        title={`${unit} 비용`}
        mode="grouped"
        series={COST_SERIES}
        columns={columns((b) => [b.comparedCostUsd, b.baselineUsd])}
        formatValue={formatCost}
        formatTick={dollarTicks}
        note="두 막대는 같은 요청들(비교 가능한 요청)의 비용입니다. 상용 모델이 답한 요청은 두 값이 거의 같습니다."
      />
    </div>
  );
}

/** Totals over the past requests of the entered key, read from the gateway's traces. */
export default function Dashboard({ active, apiKey, reload }: Props) {
  const [period, setPeriod] = useState<Period>("24h");
  const [figures, setFigures] = useState<Figures | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const latest = useRef(0); // only the newest request may update the view

  async function load(range: Period) {
    if (apiKey === "") return;
    const mine = ++latest.current;
    setLoading(true);
    const result = await fetchDashboard(apiKey, range, -new Date().getTimezoneOffset());
    if (mine !== latest.current) return;
    setFigures(result.ok ? result.data : null);
    setMessage(result.ok ? null : result.message);
    setLoading(false);
  }

  // Another key: what is on screen belongs to the old one.
  useEffect(() => {
    latest.current += 1;
    setFigures(null);
    setMessage(null);
    setLoading(false);
  }, [apiKey]);

  // Reload when the tab is opened, the period changes or it is asked for, not on every keystroke
  // in the key field.
  useEffect(() => {
    if (active) void load(period);
  }, [active, period, reload]);

  return (
    <div className="dashboard">
      <div className="page-head">
        <div>
          <h1>대시보드</h1>
          <p>입력한 키로 보낸 지난 요청입니다.</p>
        </div>
        <div className="dash-filters">
          <div className="segmented" role="group" aria-label="기간">
            {PERIODS.map((value) => (
              <button
                type="button"
                key={value}
                aria-pressed={value === period}
                onClick={() => setPeriod(value)}
              >
                {PERIOD_LABEL[value]}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="primary"
            disabled={apiKey === "" || loading}
            onClick={() => void load(period)}
          >
            {loading ? "불러오는 중…" : figures ? "새로고침" : "불러오기"}
          </button>
        </div>
      </div>

      {!figures && !message && !loading && (
        <p className="empty-state">
          {apiKey === ""
            ? "맨 위에 게이트웨이 키를 입력하고 Enter를 누르면 지난 요청이 표시됩니다."
            : "불러오기를 누르거나 키 입력칸에서 Enter를 누르세요."}
        </p>
      )}

      {message && (
        <p className="dash-message" role="alert">
          {message}
        </p>
      )}

      {figures && (
        // While reloading, keep the previous figures on screen, dimmed.
        <div className="dash-body" aria-busy={loading}>
          {figures.truncated && (
            <p className="dash-message warn">
              요청이 많아 최근 {figures.totals.requests.toLocaleString()}건만 집계했습니다. 오래된 시간대의 값은
              실제보다 작습니다.
            </p>
          )}
          <Tiles totals={figures.totals} />
          {figures.budget && <Budget budget={figures.budget} />}
          <Savings totals={figures.totals} />
          <Charts figures={figures} />
          <RecentRequests apiKey={apiKey} requests={figures.recent} />
        </div>
      )}

      <p className="dash-footnote">
        질문과 답 본문은 보여 주지 않습니다. 인증 실패, 형식 오류, 요청 한도 초과로 거절한 요청은 기록되지 않아 빠집니다.
      </p>
    </div>
  );
}

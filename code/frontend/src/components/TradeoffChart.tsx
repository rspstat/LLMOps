import { useEffect, useRef, useState } from "react";
import { niceRange, position } from "../chart";
import {
  formatAccuracy,
  formatTarget,
  formatTau,
  judgeLabel,
  type Evaluations,
} from "../evaluations";
import { formatPercent } from "../format";

const HEIGHT = 320;
const MARGIN = { top: 12, right: 16, bottom: 40, left: 46 };
const REACH = 36; // how close, in pixels, the pointer has to be to a point

/** A mark per judge, so that the lines can be told apart without their colours. */
function Shape({ judge, x, y }: { judge: string; x: number; y: number }) {
  const r = 5;
  if (judge === "tfidf") return <rect x={x - r + 0.5} y={y - r + 0.5} width={2 * r - 1} height={2 * r - 1} />;
  if (judge === "distilbert") {
    return <path d={`M${x} ${y - r - 1}L${x + r + 1} ${y}L${x} ${y + r + 1}L${x - r - 1} ${y}Z`} />;
  }
  if (judge === "llm") {
    return <path d={`M${x} ${y - r - 1}L${x + r + 1} ${y + r}L${x - r - 1} ${y + r}Z`} />;
  }
  return <circle cx={x} cy={y} r={r} />;
}

/** The width of an element, kept up to date (0 while it is hidden). */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry?.contentRect.width ?? 0));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

interface Spot {
  judge: string;
  tau: number;
  saving: number;
  accuracy: number;
  targets: number[]; // empty unless the point was chosen for a target
}

/** Saving against accuracy as the promote threshold moves, one line per judge, on the
 *  development set. Marks are the thresholds chosen for the targets. */
export default function TradeoffChart({ routing }: { routing: Evaluations["routing"] }) {
  const [frame, width] = useWidth();
  const [active, setActive] = useState<Spot | null>(null);

  const spots: Spot[] = routing.curves.flatMap(({ judge, points }) =>
    points.map((point) => {
      const choice = routing.choices.find((c) => c.judge === judge && c.tau === point.tau);
      return { judge, ...point, targets: choice?.targets.map((t) => t.target) ?? [] };
    }),
  );
  const chosen = spots.filter((spot) => spot.targets.length > 0);
  const { all_frontier, all_small } = routing.dev.baselines;
  const ends = [
    { name: "상용만", saving: all_frontier.saving, accuracy: all_frontier.accuracy },
    { name: "소형만", saving: all_small.saving, accuracy: all_small.accuracy },
  ];
  const accuracies = [...spots, ...ends].map((p) => p.accuracy);
  const savings = [...spots, ...ends].map((p) => p.saving);
  const x = niceRange(Math.min(0, ...savings), 1);
  const y = niceRange(Math.min(...accuracies), Math.max(...accuracies));
  const plotWidth = Math.max(0, width - MARGIN.left - MARGIN.right);
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const px = (saving: number) => MARGIN.left + position(saving, x.min, x.max) * plotWidth;
  const py = (accuracy: number) => MARGIN.top + (1 - position(accuracy, y.min, y.max)) * plotHeight;
  const percent = (value: number) => `${Math.round(value * 100)}%`;

  function nearest(clientX: number, clientY: number, box: DOMRect) {
    let best: Spot | null = null;
    let distance = REACH;
    for (const spot of spots) {
      const d = Math.hypot(px(spot.saving) - (clientX - box.left), py(spot.accuracy) - (clientY - box.top));
      // a chosen point wins a tie with the plain points around it
      if (d < distance || (d <= distance + 2 && spot.targets.length > 0 && !best?.targets.length)) {
        best = spot;
        distance = d;
      }
    }
    setActive(best);
  }

  const describe = (spot: Spot) =>
    `${judgeLabel(spot.judge)} 임계값 ${formatTau(spot.tau)}: 절감 ${formatPercent(spot.saving)}, 정확도 ${formatAccuracy(spot.accuracy)}`;

  return (
    <section className="panel chart" aria-labelledby="tradeoff-title">
      <header className="chart-head">
        <h2 id="tradeoff-title">임계값에 따른 절감과 정확도 (개발용 {routing.dev.items}문항)</h2>
        <ul className="legend">
          {routing.curves.map(({ judge }) => (
            <li key={judge}>
              <svg className={`mark-${judge}`} width="14" height="14" aria-hidden="true">
                <Shape judge={judge} x={7} y={7} />
              </svg>
              {judgeLabel(judge)}
            </li>
          ))}
        </ul>
      </header>
      <div className="tradeoff" ref={frame}>
        {width > 0 && (
          <svg
            width={width}
            height={HEIGHT}
            role="group"
            aria-label="가로축은 상용만 썼을 때 대비 절감, 세로축은 정확도"
            onPointerMove={(event) =>
              nearest(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect())
            }
            onPointerLeave={() => setActive(null)}
          >
            {y.ticks.map((tick) => (
              <g key={tick}>
                <line className="grid-line" x1={MARGIN.left} x2={width - MARGIN.right} y1={py(tick)} y2={py(tick)} />
                <text className="tick" x={MARGIN.left - 8} y={py(tick) + 4} textAnchor="end">
                  {percent(tick)}
                </text>
              </g>
            ))}
            {x.ticks.map((tick) => (
              <text key={tick} className="tick" x={px(tick)} y={HEIGHT - 22} textAnchor="middle">
                {percent(tick)}
              </text>
            ))}
            <text className="tick" x={MARGIN.left + plotWidth / 2} y={HEIGHT - 4} textAnchor="middle">
              상용 모델만 썼을 때 대비 절감
            </text>
            {routing.curves.map(({ judge, points }) => (
              <polyline
                key={judge}
                className={`curve mark-${judge}`}
                points={points.map((p) => `${px(p.saving)},${py(p.accuracy)}`).join(" ")}
              />
            ))}
            {ends.map((end) => (
              <g key={end.name} className="end">
                <circle cx={px(end.saving)} cy={py(end.accuracy)} r="4" />
                <text
                  className="tick"
                  x={px(end.saving) + (end.saving > 0.5 ? -8 : 8)}
                  y={py(end.accuracy) + (end.saving > 0.5 ? 16 : -8)}
                  textAnchor={end.saving > 0.5 ? "end" : "start"}
                >
                  {end.name}
                </text>
              </g>
            ))}
            {chosen.map((spot) => (
              <g
                key={`${spot.judge}-${spot.tau}`}
                className={`choice mark-${spot.judge}`}
                tabIndex={0}
                role="img"
                aria-label={`${describe(spot)}, 목표 ${spot.targets.map(formatTarget).join(", ")}에서 고름`}
                onFocus={() => setActive(spot)}
                onBlur={() => setActive(null)}
              >
                <Shape judge={spot.judge} x={px(spot.saving)} y={py(spot.accuracy)} />
              </g>
            ))}
            {active && <circle className="pointer" cx={px(active.saving)} cy={py(active.accuracy)} r="9" />}
          </svg>
        )}
        {active && (
          <div
            className={`tooltip${px(active.saving) > width / 2 ? " left" : ""}`}
            style={{ "--at": `${px(active.saving)}px` } as React.CSSProperties}
            aria-hidden="true"
          >
            <strong>{judgeLabel(active.judge)}</strong>
            <span>
              임계값 <b>{formatTau(active.tau)}</b>
            </span>
            <span>
              절감 <b>{formatPercent(active.saving)}</b>
            </span>
            <span>
              정확도 <b>{formatAccuracy(active.accuracy)}</b>
            </span>
            {active.targets.length > 0 && (
              <span>목표 {active.targets.map(formatTarget).join(", ")}에서 고른 값</span>
            )}
          </div>
        )}
      </div>
      <details className="chart-table">
        <summary>고른 임계값을 표로 보기</summary>
        <div className="table-wrap">
          <table className="plain">
            <thead>
              <tr>
                <th scope="col">판정기</th>
                <th scope="col">임계값</th>
                <th scope="col">목표</th>
                <th scope="col">절감</th>
                <th scope="col">정확도</th>
              </tr>
            </thead>
            <tbody>
              {chosen.map((spot) => (
                <tr key={`${spot.judge}-${spot.tau}`}>
                  <td>{judgeLabel(spot.judge)}</td>
                  <td>{formatTau(spot.tau)}</td>
                  <td>{spot.targets.map(formatTarget).join(", ")}</td>
                  <td>{formatPercent(spot.saving)}</td>
                  <td>{formatAccuracy(spot.accuracy)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <p className="hint chart-note">
        표시한 점은 개발용에서 목표 정확도의 신뢰 하한을 만족하는 가장 싼 임계값입니다. 선을 따라가면 임계값을 높일수록
        상용 모델로 더 보내 정확도가 오르고 절감이 줄어듭니다.
      </p>
    </section>
  );
}

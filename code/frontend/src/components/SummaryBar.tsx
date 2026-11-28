import { formatCost } from "../format";
import type { Summary } from "../summary";

type Tone = "neutral" | "small" | "frontier" | "warn" | "error";

export default function SummaryBar({ summary }: { summary: Summary }) {
  const tiles: [name: string, value: string, tone: Tone][] = [
    ["요청", String(summary.total), "neutral"],
    ["소형 선택", String(summary.small), "small"],
    ["상용 선택", String(summary.frontier), "frontier"],
    ["차단 (가드)", String(summary.blocked), "warn"],
    ["오류", String(summary.failed), "error"],
    ["대체 응답", String(summary.fallbacks), "warn"],
    ["토큰 합계", String(summary.totalTokens), "neutral"],
    ["비용 합계", formatCost(summary.totalCostUsd), "neutral"],
  ];
  return (
    <ul className="summary" aria-label="요약">
      {tiles.map(([name, value, tone]) => (
        <li key={name} data-tone={tone}>
          <span className="summary-value">{value}</span>
          <span className="summary-name">{name}</span>
        </li>
      ))}
    </ul>
  );
}

import { formatPEasy } from "../format";

/** A thin bar filled to `value` (0..1), with the number beside it. */
export default function Gauge({ value }: { value: number }) {
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <span className="gauge">
      <span className="gauge-track" aria-hidden="true">
        <span className="gauge-fill" style={{ width: `${percent}%` }} />
      </span>
      <span className="gauge-value">{formatPEasy(value)}</span>
    </span>
  );
}

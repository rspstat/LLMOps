/** The arithmetic of the dashboard's column charts. */

export interface Scale {
  max: number; // the top of the axis
  ticks: number[]; // from 0 to max
}

const NICE = [1, 2, 2.5, 5, 10];

/** Round tick values covering `largest`, in about `intervals` steps. `whole` forbids fractions. */
export function niceScale(largest: number, { whole = false, intervals = 4 } = {}): Scale {
  const top = largest > 0 ? largest : 1;
  const rough = top / intervals;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const found = NICE.map((n) => n * magnitude).find(
    (candidate) => candidate >= rough * (1 - 1e-9) && (!whole || Number.isInteger(candidate)),
  );
  const step = whole ? Math.max(1, found ?? 10 * magnitude) : (found ?? 10 * magnitude);
  const count = Math.max(1, Math.ceil(top / step - 1e-9));
  const ticks = Array.from({ length: count + 1 }, (_, i) => i * step);
  return { max: count * step, ticks };
}

/** Round tick values around [`low`, `high`] for an axis that need not start at zero. */
export function niceRange(low: number, high: number, intervals = 5): Scale & { min: number } {
  const span = high > low ? high - low : 1;
  const rough = span / intervals;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = NICE.map((n) => n * magnitude).find((s) => s >= rough * (1 - 1e-9)) ?? 10 * magnitude;
  const first = Math.floor(low / step + 1e-9);
  const last = Math.max(first + 1, Math.ceil(high / step - 1e-9));
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
  return { min: first * step, max: last * step, ticks };
}

/** Where `value` sits between `min` and `max`, from 0 to 1, clamped. */
export function position(value: number, min: number, max: number): number {
  return Math.min(1, Math.max(0, (value - min) / (max - min || 1)));
}

/** Decimal places needed to write multiples of `step` exactly. */
export function decimalsFor(step: number): number {
  for (let places = 0; places < 12; places += 1) {
    const scaled = step * 10 ** places;
    if (Math.abs(scaled - Math.round(scaled)) < 1e-6) return places;
  }
  return 12;
}

export function dollarTicks(scale: Scale): (value: number) => string {
  const places = decimalsFor(scale.ticks[1] ?? scale.max);
  return (value) => (value === 0 ? "$0" : `$${value.toFixed(places)}`);
}

/** Which columns get a time label: at most `wanted`, evenly spaced, the latest always among them.
 *  Listed latest first, so that a narrow screen can keep every other one. */
export function labelledColumns(count: number, wanted = 8): number[] {
  const stride = Math.max(1, Math.ceil(count / wanted));
  const chosen: number[] = [];
  for (let index = count - 1; index >= 0; index -= stride) chosen.push(index);
  return chosen;
}

/** Height of a value as a percentage of the axis. */
export function heightPercent(value: number, scale: Scale): number {
  return Math.min(100, Math.max(0, (value / scale.max) * 100));
}

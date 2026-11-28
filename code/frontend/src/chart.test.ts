import { describe, expect, it } from "vitest";
import {
  decimalsFor,
  dollarTicks,
  heightPercent,
  labelledColumns,
  niceRange,
  niceScale,
  position,
} from "./chart";

describe("niceScale", () => {
  it("covers the largest value with round steps from zero", () => {
    expect(niceScale(87)).toEqual({ max: 100, ticks: [0, 25, 50, 75, 100] });
    expect(niceScale(100)).toEqual({ max: 100, ticks: [0, 25, 50, 75, 100] });
    expect(niceScale(7).max).toBeGreaterThanOrEqual(7);
  });

  it("works for the tiny sums of single requests", () => {
    const scale = niceScale(0.000173);
    expect(scale.ticks[1]).toBeCloseTo(0.00005, 12);
    expect(scale.max).toBeCloseTo(0.0002, 12);
  });

  it("never splits a count", () => {
    expect(niceScale(1, { whole: true })).toEqual({ max: 1, ticks: [0, 1] });
    expect(niceScale(3, { whole: true }).ticks).toEqual([0, 1, 2, 3]);
    expect(niceScale(10, { whole: true }).ticks).toEqual([0, 5, 10]);
    for (const largest of [1, 2, 5, 9, 11, 26, 999, 5000]) {
      const { ticks, max } = niceScale(largest, { whole: true });
      expect(ticks.every(Number.isInteger)).toBe(true);
      expect(max).toBeGreaterThanOrEqual(largest);
      expect(ticks.length).toBeLessThanOrEqual(6);
    }
  });

  it("still draws an axis when there is nothing to show", () => {
    expect(niceScale(0, { whole: true })).toEqual({ max: 1, ticks: [0, 1] });
  });
});

describe("tick labels", () => {
  it("uses as many decimals as the step needs", () => {
    expect(decimalsFor(25)).toBe(0);
    expect(decimalsFor(2.5)).toBe(1);
    expect(decimalsFor(0.00005)).toBe(5);
    expect(decimalsFor(0.000025)).toBe(6);
  });

  it("writes dollar ticks without rounding steps away", () => {
    const scale = niceScale(0.00009);
    const format = dollarTicks(scale);
    const labels = scale.ticks.map(format);
    expect(labels[0]).toBe("$0");
    expect(new Set(labels).size).toBe(labels.length);
    expect(labels.at(-1)).toBe(`$${scale.max.toFixed(decimalsFor(scale.ticks[1] ?? 0))}`);
  });
});

describe("an axis that need not start at zero", () => {
  it("rounds both ends outwards", () => {
    const accuracy = niceRange(0.906, 0.99);
    expect(accuracy.min).toBeCloseTo(0.9, 9);
    expect(accuracy.max).toBeGreaterThanOrEqual(0.99);
    expect(accuracy.ticks.length).toBeLessThanOrEqual(7);
    const saving = niceRange(-0.15, 1);
    expect(saving.min).toBeCloseTo(-0.25, 9);
    expect(saving.max).toBeCloseTo(1, 9);
  });

  it("copes with a single value", () => {
    const { min, max, ticks } = niceRange(3, 3);
    expect(max).toBeGreaterThan(min);
    expect(ticks.length).toBeGreaterThan(1);
  });

  it("places values between the ends", () => {
    expect(position(0.95, 0.9, 1)).toBeCloseTo(0.5, 9);
    expect(position(0.5, 0.9, 1)).toBe(0);
    expect(position(2, 0.9, 1)).toBe(1);
    expect(position(1, 1, 1)).toBe(0);
  });
});

describe("columns", () => {
  it("labels evenly spaced columns and always the latest", () => {
    expect(labelledColumns(7)).toEqual([6, 5, 4, 3, 2, 1, 0]);
    expect(labelledColumns(24)).toEqual([23, 20, 17, 14, 11, 8, 5, 2]);
    const month = labelledColumns(30);
    expect(month[0]).toBe(29);
    expect(month.length).toBeLessThanOrEqual(8);
  });

  it("keeps bar heights inside the plot", () => {
    const scale = { max: 4, ticks: [0, 2, 4] };
    expect(heightPercent(1, scale)).toBe(25);
    expect(heightPercent(9, scale)).toBe(100);
    expect(heightPercent(-1, scale)).toBe(0);
  });
});

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import Evaluations from "./components/Evaluations";
import {
  CATEGORY_LABEL,
  configRows,
  DETECTOR_LABEL,
  evaluations,
  formatAccuracy,
  formatTarget,
  formatTau,
  isDefault,
  JUDGE_LABEL,
  JUDGE_NOTE,
} from "./evaluations";

const { routing, guard } = evaluations;

describe("the recorded results", () => {
  it("has words for every judge, detector and attack category in the file", () => {
    for (const { judge } of routing.judges) {
      expect(JUDGE_LABEL[judge], judge).toBeTruthy();
      expect(JUDGE_NOTE[judge], judge).toBeTruthy();
    }
    for (const { detector } of guard.detectors) expect(DETECTOR_LABEL[detector], detector).toBeTruthy();
    for (const { category } of guard.categories) expect(CATEGORY_LABEL[category], category).toBeTruthy();
  });

  it("marks exactly one setting as the default", () => {
    expect(routing.choices.filter((choice) => isDefault(routing, choice))).toHaveLength(1);
    expect(configRows(routing).filter((row) => row.isDefault)).toHaveLength(1);
  });

  it("lists the two single models first, then every chosen setting", () => {
    const rows = configRows(routing);
    expect(rows.slice(0, 2).map((row) => row.name)).toEqual(["상용 모델만", "소형 모델만"]);
    expect(rows).toHaveLength(2 + routing.choices.length);
    expect(new Set(rows.map((row) => row.id)).size).toBe(rows.length);
  });

  it("has a curve for every judge, with its chosen thresholds on it", () => {
    for (const choice of routing.choices) {
      const curve = routing.curves.find((c) => c.judge === choice.judge);
      expect(curve?.points.some((point) => point.tau === choice.tau)).toBe(true);
    }
  });

  it("never rounds an accuracy away from the report's figure", () => {
    expect([0.955, 0.9825, 0.9425, 0.96, 0.9, 1].map(formatAccuracy)).toEqual([
      "95.5%",
      "98.25%",
      "94.25%",
      "96.0%",
      "90.0%",
      "100.0%",
    ]);
  });

  it("keeps each curve in the order of its thresholds", () => {
    for (const { points } of routing.curves) {
      const taus = points.map((point) => point.tau);
      expect(taus).toEqual([...taus].sort((a, b) => a - b));
    }
  });

  it("writes thresholds and targets as the reports do", () => {
    expect([0.51, 0.845612, 1, 0.9, 0.74].map(formatTau)).toEqual(["0.51", "0.846", "1", "0.9", "0.74"]);
    expect([0.95, 0.92, 0.9].map(formatTarget)).toEqual(["95%", "92%", "90%"]);
  });
});

describe("the evaluation page", () => {
  const html = renderToStaticMarkup(createElement(Evaluations));

  it("shows the headline figures of the default setting", () => {
    expect(html).toContain("95.5%"); // accuracy on the holdout
    expect(html).toContain("51.6%"); // saved against the frontier model alone
    expect(html).toContain("23.8%"); // detection with the default rules
    expect(html).toContain("58.7%"); // with the classifier added
    expect(html).toContain("0 / 320");
  });

  it("says when a target was missed, and how to read the numbers", () => {
    expect(html).toContain("95% 불합격");
    expect(html).toContain("사람이 검토하지 않았습니다");
  });
});

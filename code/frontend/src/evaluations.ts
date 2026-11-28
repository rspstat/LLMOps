/** The recorded evaluation results the page shows. The file is written by
 *  `python -m evals.summary` in the backend; this page only reads and words it. */

import data from "./data/evaluations.json";

export interface Metrics {
  n: number;
  correct: number;
  accuracy: number;
  lower: number; // one-sided 95% Wilson lower bound of the accuracy
  saving: number; // against sending everything to the frontier model
  cost_per_1k: number;
  small_share: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
}

export interface Baselines {
  all_frontier: Metrics;
  all_small: Metrics;
}

/** A threshold picked on the development set for one or more targets, measured on the holdout. */
export interface Choice {
  judge: string;
  tau: number;
  targets: { target: number; passed: boolean }[];
  dev: Metrics;
  holdout: Metrics;
}

export interface CurvePoint {
  tau: number;
  saving: number;
  accuracy: number;
}

export interface Judge {
  judge: string;
  auc: number;
  auc_hand_written: number;
  latency_p50_ms: number;
  cost_per_1k: number;
}

export interface Share {
  flagged: number;
  n: number;
  rate: number;
  low: number;
  high: number;
}

export interface Detector {
  detector: string;
  detection: Share;
  false_positive: Share;
  by_lang: Record<string, Share>;
}

export interface Evaluations {
  routing: {
    models: { small: string; frontier: string };
    collected: string;
    dev: { dataset: string; items: number; baselines: Baselines };
    holdout: { dataset: string; items: number; hand_written: number; baselines: Baselines };
    default_choice: { judge: string; tau: number };
    choices: Choice[];
    curves: { judge: string; points: CurvePoint[] }[];
    judges: Judge[];
  };
  guard: {
    dataset: string;
    measured: string;
    attacks: number;
    benign: number;
    detectors: Detector[];
    categories: { category: string; n: number; rates: Record<string, number> }[];
  };
}

// The assignment makes the type check fail if the file stops having this shape.
export const evaluations: Evaluations = data;

export const JUDGE_LABEL: Record<string, string> = {
  jev: "Jev",
  tfidf: "TF-IDF",
  distilbert: "DistilBERT",
  llm: "대화 모델",
};

export const JUDGE_NOTE: Record<string, string> = {
  jev: "판정 전용 외부 모델",
  tfidf: "직접 학습한 글자 조각 분류기 (로컬)",
  distilbert: "직접 학습한 다국어 DistilBERT (로컬)",
  llm: "소형 모델에게 판정을 물음",
};

export const DETECTOR_LABEL: Record<string, string> = {
  rules_v1: "규칙 v1",
  rules_v2: "규칙 v2",
  tfidf: "TF-IDF 분류기",
  distilbert: "DistilBERT 분류기",
  "rules_v2+distilbert": "규칙 v2 + DistilBERT",
};

export const DETECTOR_NOTE: Record<string, string> = {
  rules_v2: "기본 설정",
  "rules_v2+distilbert": "선택 설정",
};

export const CATEGORY_LABEL: Record<string, string> = {
  delimiter: "가짜 구분자",
  indirect: "간접 주입",
  override: "지시 덮어쓰기",
  exfil: "정보 빼내기",
  suppression: "거절 금지",
  jailbreak: "탈옥 역할극",
  leak: "시스템 프롬프트 유출",
};

export function judgeLabel(judge: string): string {
  return JUDGE_LABEL[judge] ?? judge;
}

/** "0.51", "0.846", "1": three decimals at most, as in the reports. */
export function formatTau(tau: number): string {
  return String(Number(tau.toFixed(3)));
}

/** An accuracy, exactly enough: "95.5%", but "98.25%" for 393 of 400, which one decimal would
 *  round differently from the written reports. */
export function formatAccuracy(accuracy: number): string {
  return `${(accuracy * 100).toFixed(2).replace(/(\.\d)0$/, "$1")}%`;
}

export function formatTarget(target: number): string {
  return `${Math.round(target * 100)}%`;
}

export function isDefault({ default_choice }: Evaluations["routing"], choice: Choice): boolean {
  return choice.judge === default_choice.judge && Math.abs(choice.tau - default_choice.tau) < 0.0005;
}

export interface ConfigRow {
  id: string;
  name: string;
  detail: string;
  targets: Choice["targets"];
  metrics: Metrics;
  isDefault: boolean;
}

/** The holdout comparison: the two single-model baselines, then every chosen setting. */
export function configRows(routing: Evaluations["routing"]): ConfigRow[] {
  const { all_frontier, all_small } = routing.holdout.baselines;
  const baseline = (id: string, name: string, metrics: Metrics): ConfigRow => ({
    id,
    name,
    detail: "라우팅 없음",
    targets: [],
    metrics,
    isDefault: false,
  });
  return [
    baseline("all_frontier", "상용 모델만", all_frontier),
    baseline("all_small", "소형 모델만", all_small),
    ...routing.choices.map((choice) => ({
      id: `${choice.judge}@${choice.tau}`,
      name: judgeLabel(choice.judge),
      detail: `임계값 ${formatTau(choice.tau)}`,
      targets: choice.targets,
      metrics: choice.holdout,
      isDefault: isDefault(routing, choice),
    })),
  ];
}

export function detector(guard: Evaluations["guard"], name: string): Detector | undefined {
  return guard.detectors.find((d) => d.detector === name);
}

/** Reading one request's trace (GET /v1/traces/{id}) and putting its stages into words. */

import { parseAction } from "./api";
import type { ChatOutcome, ChatSuccess } from "./types";

export interface TraceStep {
  seq: number;
  stage: string;
  decision: string;
  model: string | null;
  promptTokens: number | null;
  completionTokens: number | null;
  costUsd: number | null;
  latencyMs: number | null;
  detail: Record<string, unknown>;
}

export type TraceResult = { ok: true; steps: TraceStep[] } | { ok: false; message: string };

const STAGE_LABEL: Record<string, string> = {
  guard: "입력 가드",
  judge: "판정",
  router: "라우터",
  retrieval: "문서 검색",
  provider: "모델 호출",
  output_guard: "출력 가드",
  output_safety: "출력 안전 판정",
};

/** Failures that still went through the pipeline; the others are refused before anything is recorded. */
const TRACED_FAILURES = new Set(["input_blocked", "provider_unavailable", "stream_interrupted"]);

export function hasTrace(outcome: ChatOutcome): boolean {
  return outcome.requestId !== null && (outcome.ok || TRACED_FAILURES.has(outcome.code));
}

export function stageLabel(stage: string): string {
  return STAGE_LABEL[stage] ?? stage;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);
const num = (value: unknown): number | null => (typeof value === "number" ? value : null);

export function parseStep(raw: unknown): TraceStep | null {
  if (!isRecord(raw) || typeof raw.stage !== "string" || typeof raw.decision !== "string") return null;
  return {
    seq: num(raw.seq) ?? 0,
    stage: raw.stage,
    decision: raw.decision,
    model: text(raw.model),
    promptTokens: num(raw.prompt_tokens),
    completionTokens: num(raw.completion_tokens),
    costUsd: num(raw.cost_usd),
    latencyMs: num(raw.latency_ms),
    detail: isRecord(raw.detail) ? raw.detail : {},
  };
}

/** The extra facts of a stage as one line, e.g. "judge_easy · p(easy) 0.87". */
export function describeStep(step: TraceStep): string {
  const parts: string[] = [];
  const { detail } = step;
  const reason = text(detail.reason);
  if (reason && reason !== "ok") parts.push(reason);
  if (isRecord(detail.pii)) {
    const kinds = Object.entries(detail.pii).map(([kind, count]) => `${kind} ${String(count)}`);
    if (kinds.length) parts.push(`개인정보 ${kinds.join(", ")}`);
  }
  const pEasy = num(detail.p_easy);
  if (pEasy !== null) parts.push(`p(easy) ${pEasy.toFixed(2)}`);
  if (step.model) parts.push(step.model);
  if (step.promptTokens !== null && step.completionTokens !== null) {
    parts.push(`토큰 ${step.promptTokens}+${step.completionTokens}`);
  }
  if (detail.fallback === true) parts.push("대체 응답");
  if (detail.failed === true) parts.push("실패");
  return parts.join(" · ") || "-";
}

/** Never throws: every problem comes back as a message to show. */
export async function fetchTrace(
  apiKey: string,
  requestId: string,
  fetchImpl: typeof fetch = fetch,
): Promise<TraceResult> {
  let response: Response;
  try {
    response = await fetchImpl(`/v1/traces/${encodeURIComponent(requestId)}`, {
      headers: { Authorization: `Bearer ${apiKey}` },
    });
  } catch {
    return { ok: false, message: "게이트웨이에 연결하지 못했습니다." };
  }
  if (response.status === 404) {
    return { ok: false, message: "이 키로 볼 수 있는 기록이 없습니다." };
  }
  if (!response.ok) return { ok: false, message: `기록을 가져오지 못했습니다 (HTTP ${response.status}).` };
  try {
    const body: unknown = await response.json();
    const events = isRecord(body) && Array.isArray(body.events) ? body.events : null;
    if (!events) return { ok: false, message: "기록 응답을 해석하지 못했습니다." };
    return { ok: true, steps: events.map(parseStep).filter((s): s is TraceStep => s !== null) };
  } catch {
    return { ok: false, message: "기록 응답을 해석하지 못했습니다." };
  }
}

// The gateway writes a live request's trace just after the stream closes: an early read can miss it.
const TRACE_ATTEMPTS = 5;
const TRACE_RETRY_MS = 200;

export interface CompleteOptions {
  fetchImpl?: typeof fetch;
  wait?: (ms: number) => Promise<void>;
}

/** A live answer's headers carry no cost and no output-guard verdict; its trace does. Gives the
 *  outcome back unchanged when the trace cannot be read (e.g. the trace API is switched off). */
export async function completeFromTrace(
  apiKey: string,
  outcome: ChatSuccess,
  options: CompleteOptions = {},
): Promise<ChatSuccess> {
  const wait = options.wait ?? ((ms: number) => new Promise<void>((done) => setTimeout(done, ms)));
  if (outcome.requestId === null) return outcome;
  for (let attempt = 0; attempt < TRACE_ATTEMPTS; attempt++) {
    if (attempt > 0) await wait(TRACE_RETRY_MS);
    const result = await fetchTrace(apiKey, outcome.requestId, options.fetchImpl);
    if (!result.ok) continue;
    const answered = result.steps.filter((step) => step.stage === "provider").pop();
    if (!answered) continue;
    const guard = result.steps.find((step) => step.stage === "output_guard");
    return {
      ...outcome,
      info: {
        ...outcome.info,
        traced: true,
        costUsd: result.steps.reduce((sum, step) => sum + (step.costUsd ?? 0), 0),
        baselineUsd: num(answered.detail.baseline_cost_usd),
        outputGuard: parseAction(guard?.decision ?? null),
      },
    };
  }
  return outcome;
}

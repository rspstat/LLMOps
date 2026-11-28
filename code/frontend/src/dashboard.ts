/** Reading GET /v1/dashboard and putting its figures into words. */

import type { GuardAction, Route } from "./types";

export const PERIODS = ["24h", "7d", "30d"] as const;
export type Period = (typeof PERIODS)[number];
export const PERIOD_LABEL: Record<Period, string> = { "24h": "24시간", "7d": "7일", "30d": "30일" };

export type RequestStatus = "answered" | "blocked" | "failed";

/** Requests by outcome; `small` and `frontier` are the router's choice for answered ones. */
export interface Counts {
  small: number;
  frontier: number;
  blocked: number;
  failed: number;
}

export interface Money {
  costUsd: number; // everything spent
  comparedCostUsd: number; // the part spent on requests that have a baseline
  baselineUsd: number; // those requests priced on the frontier model alone
}

export interface Bucket extends Counts, Money {
  start: string; // ISO 8601 in the viewer's offset, e.g. "2026-11-28T23:00:00+09:00"
}

export interface Totals extends Counts, Money {
  requests: number;
  answered: number;
  blockedBy: [reason: string, count: number][]; // most frequent first
  fallbacks: number;
  piiMasked: number;
  outputFlagged: number;
  promptTokens: number;
  completionTokens: number;
  compared: number;
  savedUsd: number;
  savedRate: number | null;
  latencyP50Ms: number | null;
  latencyP95Ms: number | null;
}

export interface RecentRequest {
  requestId: string;
  createdAt: string;
  status: RequestStatus;
  blockReason: string | null;
  route: Route | null;
  pEasy: number | null;
  model: string | null;
  fallback: boolean;
  piiMasked: boolean;
  outputGuard: GuardAction | null;
  costUsd: number;
  latencyMs: number;
}

/** Spending against one of the gateway's limits. All keys together, whatever the chosen period. */
export interface BudgetPeriod {
  period: "day" | "month";
  limitUsd: number;
  spentUsd: number;
  resetsAt: string; // ISO 8601 on the server's clock
}

export interface Dashboard {
  period: Period;
  bucketSeconds: number;
  truncated: boolean;
  totals: Totals;
  buckets: Bucket[];
  recent: RecentRequest[];
  budget: BudgetPeriod[] | null; // empty: no limit is set; null: this gateway does not say
}

export type DashboardResult = { ok: true; data: Dashboard } | { ok: false; message: string };

type Json = Record<string, unknown>;

class Malformed extends Error {}

function record(value: unknown): Json {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Malformed();
  return value as Json;
}

function list(value: unknown): unknown[] {
  if (!Array.isArray(value)) throw new Malformed();
  return value;
}

function num(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Malformed();
  return value;
}

function str(value: unknown): string {
  if (typeof value !== "string") throw new Malformed();
  return value;
}

const maybe = <T>(value: unknown, read: (v: unknown) => T): T | null =>
  value === null || value === undefined ? null : read(value);

function counts(raw: Json): Counts {
  return {
    small: num(raw.small),
    frontier: num(raw.frontier),
    blocked: num(raw.blocked),
    failed: num(raw.failed),
  };
}

function money(raw: Json): Money {
  return {
    costUsd: num(raw.cost_usd),
    comparedCostUsd: num(raw.compared_cost_usd),
    baselineUsd: num(raw.baseline_usd),
  };
}

function totals(raw: Json): Totals {
  const blockedBy = Object.entries(record(raw.blocked_by)).map(
    ([reason, count]): [string, number] => [reason, num(count)],
  );
  blockedBy.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return {
    ...counts(raw),
    ...money(raw),
    requests: num(raw.requests),
    answered: num(raw.answered),
    blockedBy,
    fallbacks: num(raw.fallbacks),
    piiMasked: num(raw.pii_masked),
    outputFlagged: num(raw.output_flagged),
    promptTokens: num(raw.prompt_tokens),
    completionTokens: num(raw.completion_tokens),
    compared: num(raw.compared),
    savedUsd: num(raw.saved_usd),
    savedRate: maybe(raw.saved_rate, num),
    latencyP50Ms: maybe(raw.latency_p50_ms, num),
    latencyP95Ms: maybe(raw.latency_p95_ms, num),
  };
}

function recent(value: unknown): RecentRequest {
  const raw = record(value);
  const status = str(raw.status);
  if (status !== "answered" && status !== "blocked" && status !== "failed") throw new Malformed();
  const route = raw.route;
  const action = raw.output_guard;
  return {
    requestId: str(raw.request_id),
    createdAt: str(raw.created_at),
    status,
    blockReason: maybe(raw.block_reason, str),
    route: route === "small" || route === "frontier" ? route : null,
    pEasy: maybe(raw.p_easy, num),
    model: maybe(raw.model, str),
    fallback: raw.fallback === true,
    piiMasked: raw.pii_masked === true,
    outputGuard: action === "allow" || action === "mask" || action === "block" ? action : null,
    costUsd: num(raw.cost_usd),
    latencyMs: num(raw.latency_ms),
  };
}

function budgetPeriod(value: unknown): BudgetPeriod {
  const raw = record(value);
  const period = raw.period;
  if (period !== "day" && period !== "month") throw new Malformed();
  return {
    period,
    limitUsd: num(raw.limit_usd),
    spentUsd: num(raw.spent_usd),
    resetsAt: str(raw.resets_at),
  };
}

/** null when the body is not a dashboard. */
export function parseDashboard(body: unknown): Dashboard | null {
  try {
    const raw = record(body);
    const period = PERIODS.find((p) => p === raw.period);
    if (!period) return null;
    return {
      period,
      bucketSeconds: num(raw.bucket_seconds),
      truncated: raw.truncated === true,
      totals: totals(record(raw.totals)),
      buckets: list(raw.buckets).map((value) => {
        const bucket = record(value);
        return { start: str(bucket.start), ...counts(bucket), ...money(bucket) };
      }),
      recent: list(raw.recent).map(recent),
      budget: raw.budget === undefined ? null : list(raw.budget).map(budgetPeriod),
    };
  } catch (error) {
    if (error instanceof Malformed) return null;
    throw error;
  }
}

/** Never throws: every problem comes back as a message to show. */
export async function fetchDashboard(
  apiKey: string,
  period: Period,
  utcOffsetMinutes: number,
  fetchImpl: typeof fetch = fetch,
): Promise<DashboardResult> {
  const query = new URLSearchParams({
    period,
    utc_offset_minutes: String(utcOffsetMinutes),
  });
  let response: Response;
  try {
    response = await fetchImpl(`/v1/dashboard?${query}`, {
      headers: { Authorization: `Bearer ${apiKey}` },
    });
  } catch {
    return { ok: false, message: "게이트웨이에 연결하지 못했습니다." };
  }
  if (response.status === 401) {
    return { ok: false, message: "게이트웨이 키가 올바르지 않습니다 (HTTP 401)." };
  }
  if (response.status === 404) {
    return {
      ok: false,
      message:
        "이 게이트웨이에서는 대시보드를 쓸 수 없습니다 (HTTP 404). 서버를 켠 지 오래됐다면 다시 시작하세요. TRACE_API_ENABLED=false 이면 꺼진 상태입니다.",
    };
  }
  if (!response.ok) {
    return { ok: false, message: `집계를 가져오지 못했습니다 (HTTP ${response.status}).` };
  }
  try {
    const data = parseDashboard(await response.json());
    if (data) return { ok: true, data };
  } catch {
    // not JSON
  }
  return { ok: false, message: "집계 응답을 해석하지 못했습니다." };
}

export type BudgetLevel = "ok" | "near" | "reached";

/** How close spending is to a limit: from 80% it is worth a warning. */
export function budgetLevel({ spentUsd, limitUsd }: BudgetPeriod): BudgetLevel {
  if (spentUsd >= limitUsd) return "reached";
  return spentUsd >= 0.8 * limitUsd ? "near" : "ok";
}

/** A limit as it was written: "$0.50", "$20.00", "$0.005". */
export function formatLimit(usd: number): string {
  return `$${Number(usd.toFixed(2)) === usd ? usd.toFixed(2) : String(usd)}`;
}

const BLOCK_REASON: Record<string, string> = {
  prompt_injection: "인젝션",
  input_too_long: "길이 초과",
  empty_input: "빈 입력",
  pii: "개인정보",
};

export function blockReasonLabel(reason: string): string {
  return BLOCK_REASON[reason] ?? reason;
}

/** The label of a bucket on the time axis, read straight from its local timestamp. */
export function bucketLabel(start: string, bucketSeconds: number): string {
  if (bucketSeconds < 86_400) return `${Number(start.slice(11, 13))}시`;
  return `${Number(start.slice(5, 7))}/${Number(start.slice(8, 10))}`;
}

/** The same bucket spelled out, e.g. "11/28 23시". */
export function bucketTitle(start: string, bucketSeconds: number): string {
  const day = bucketLabel(start, 86_400);
  return bucketSeconds < 86_400 ? `${day} ${bucketLabel(start, bucketSeconds)}` : day;
}

const pad = (n: number): string => String(n).padStart(2, "0");

/** A stored time (UTC, with microseconds) on the viewer's clock: "11-28 23:04:05". */
export function formatTime(iso: string): string {
  // Date only promises to read milliseconds.
  const time = new Date(iso.replace(/(\.\d{3})\d+/, "$1"));
  if (Number.isNaN(time.getTime())) return iso;
  const day = `${pad(time.getMonth() + 1)}-${pad(time.getDate())}`;
  return `${day} ${pad(time.getHours())}:${pad(time.getMinutes())}:${pad(time.getSeconds())}`;
}

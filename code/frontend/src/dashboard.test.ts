import { describe, expect, it } from "vitest";
import {
  blockReasonLabel,
  bucketLabel,
  bucketTitle,
  budgetLevel,
  fetchDashboard,
  formatLimit,
  formatTime,
  parseDashboard,
} from "./dashboard";

const COUNTS = { small: 2, frontier: 1, blocked: 1, failed: 0 };
const MONEY = { cost_usd: 0.003, compared_cost_usd: 0.002, baseline_usd: 0.01 };
const RECENT = {
  request_id: "r-1",
  created_at: "2026-11-28T14:30:00.123456+00:00",
  status: "answered",
  block_reason: null,
  route: "small",
  p_easy: 0.91,
  model: "m",
  fallback: false,
  pii_masked: true,
  output_guard: "allow",
  prompt_tokens: 10,
  completion_tokens: 5,
  cost_usd: 0.001,
  baseline_usd: 0.004,
  latency_ms: 812,
};
const BODY = {
  period: "24h",
  since: "2026-11-27T15:00:00.000000+00:00",
  bucket_seconds: 3600,
  truncated: false,
  totals: {
    ...COUNTS,
    ...MONEY,
    requests: 4,
    answered: 3,
    blocked_by: { empty_input: 1, prompt_injection: 3 },
    fallbacks: 0,
    pii_masked: 1,
    output_flagged: 0,
    prompt_tokens: 30,
    completion_tokens: 15,
    compared: 2,
    saved_usd: 0.008,
    saved_rate: 0.8,
    latency_p50_ms: 812,
    latency_p95_ms: null,
  },
  buckets: [{ start: "2026-11-28T23:00:00+09:00", ...COUNTS, ...MONEY }],
  recent: [RECENT],
};

function answering(response: Response | Error) {
  const calls: { url: string; init: RequestInit }[] = [];
  const impl = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    if (response instanceof Error) throw response;
    return response;
  }) as unknown as typeof fetch;
  return { impl, calls };
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("parseDashboard", () => {
  it("reads the gateway's field names", () => {
    const data = parseDashboard(BODY);
    expect(data).toMatchObject({ period: "24h", bucketSeconds: 3600, truncated: false });
    expect(data?.totals).toMatchObject({
      requests: 4,
      comparedCostUsd: 0.002,
      baselineUsd: 0.01,
      savedRate: 0.8,
      latencyP95Ms: null,
    });
    expect(data?.buckets[0]).toMatchObject({ small: 2, costUsd: 0.003 });
    expect(data?.recent[0]).toMatchObject({
      requestId: "r-1",
      status: "answered",
      route: "small",
      piiMasked: true,
      latencyMs: 812,
    });
  });

  it("puts the most frequent block reason first", () => {
    expect(parseDashboard(BODY)?.totals.blockedBy).toEqual([
      ["prompt_injection", 3],
      ["empty_input", 1],
    ]);
  });

  it("accepts a blocked request with nothing but its category", () => {
    const blocked = {
      ...RECENT,
      status: "blocked",
      block_reason: "pii",
      route: null,
      p_easy: null,
      model: null,
      output_guard: null,
    };
    expect(parseDashboard({ ...BODY, recent: [blocked] })?.recent[0]).toMatchObject({
      status: "blocked",
      blockReason: "pii",
      route: null,
      model: null,
      outputGuard: null,
    });
  });

  it("refuses anything that is not a dashboard", () => {
    expect(parseDashboard(null)).toBeNull();
    expect(parseDashboard({})).toBeNull();
    expect(parseDashboard({ ...BODY, period: "1y" })).toBeNull();
    expect(parseDashboard({ ...BODY, buckets: "none" })).toBeNull();
    expect(parseDashboard({ ...BODY, totals: { ...BODY.totals, requests: "4" } })).toBeNull();
    expect(parseDashboard({ ...BODY, recent: [{ ...RECENT, status: "lost" }] })).toBeNull();
  });
});

describe("budget", () => {
  const DAY = {
    period: "day",
    limit_usd: 0.5,
    spent_usd: 0.1,
    resets_at: "2026-11-29T00:00:00+09:00",
  };

  it("reads the limits, and tells none from a gateway that does not say", () => {
    expect(parseDashboard({ ...BODY, budget: [DAY] })?.budget).toEqual([
      { period: "day", limitUsd: 0.5, spentUsd: 0.1, resetsAt: DAY.resets_at },
    ]);
    expect(parseDashboard({ ...BODY, budget: [] })?.budget).toEqual([]);
    expect(parseDashboard(BODY)?.budget).toBeNull();
    expect(parseDashboard({ ...BODY, budget: [{ ...DAY, period: "year" }] })).toBeNull();
    expect(parseDashboard({ ...BODY, budget: {} })).toBeNull();
  });

  it("warns from 80% and says when the limit is reached", () => {
    const at = (spentUsd: number) =>
      budgetLevel({ period: "day", limitUsd: 10, spentUsd, resetsAt: "" });
    expect([at(0), at(7.99), at(8), at(9.99), at(10), at(12)]).toEqual([
      "ok",
      "ok",
      "near",
      "near",
      "reached",
      "reached",
    ]);
  });

  it("writes a limit without rounding it away", () => {
    expect(formatLimit(0.5)).toBe("$0.50");
    expect(formatLimit(20)).toBe("$20.00");
    expect(formatLimit(0.005)).toBe("$0.005");
  });
});

describe("fetchDashboard", () => {
  it("sends the key as a header and the period and offset in the query", async () => {
    const { impl, calls } = answering(json(BODY));
    const result = await fetchDashboard("secret-key", "7d", 540, impl);
    expect(result.ok).toBe(true);
    expect(calls[0]?.url).toBe("/v1/dashboard?period=7d&utc_offset_minutes=540");
    expect(calls[0]?.url).not.toContain("secret-key");
    expect(calls[0]?.init.headers).toEqual({ Authorization: "Bearer secret-key" });
  });

  it.each([
    [json({}, 401), "401"],
    [json({}, 404), "TRACE_API_ENABLED"],
    [json({}, 500), "500"],
    [json({ unexpected: true }), "해석"],
    [new Response("<html>", { status: 200 }), "해석"],
    [new Error("offline"), "연결"],
  ])("turns a problem into a message", async (response, words) => {
    const result = await fetchDashboard("k", "24h", 0, answering(response).impl);
    expect(result).toMatchObject({ ok: false });
    expect(result.ok ? "" : result.message).toContain(words);
  });
});

describe("labels", () => {
  it("reads hours and days from the viewer's local timestamp", () => {
    const start = "2026-11-08T09:00:00+09:00";
    expect(bucketLabel(start, 3600)).toBe("9시");
    expect(bucketLabel(start, 86_400)).toBe("11/8");
    expect(bucketTitle(start, 3600)).toBe("11/8 9시");
    expect(bucketTitle(start, 86_400)).toBe("11/8");
  });

  it("names block reasons and keeps unknown ones as they are", () => {
    expect(blockReasonLabel("prompt_injection")).toBe("인젝션");
    expect(blockReasonLabel("something_new")).toBe("something_new");
  });

  it("shows a stored time on the local clock", () => {
    const local = new Date(2026, 10, 28, 23, 4, 5, 123);
    const stored = local.toISOString().replace(/\.\d{3}Z$/, ".123456+00:00");
    expect(formatTime(stored)).toBe("11-28 23:04:05");
    expect(formatTime("not a time")).toBe("not a time");
  });
});

import { describe, expect, it } from "vitest";
import {
  completeFromTrace,
  describeStep,
  fetchTrace,
  hasTrace,
  parseStep,
  stageLabel,
  type TraceStep,
} from "./trace";
import type { ChatFailure, ChatSuccess } from "./types";

const EVENT = {
  seq: 1,
  stage: "router",
  decision: "small",
  model: null,
  prompt_tokens: null,
  completion_tokens: null,
  cost_usd: null,
  latency_ms: 3,
  detail: { reason: "judge_easy", p_easy: 0.868 },
};

function step(overrides: Partial<TraceStep> = {}): TraceStep {
  return { ...(parseStep(EVENT) as TraceStep), ...overrides };
}

function answering(response: Response | Error) {
  const calls: { url: string; init: RequestInit }[] = [];
  const impl = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    if (response instanceof Error) throw response;
    return response;
  }) as unknown as typeof fetch;
  return { impl, calls };
}

describe("parseStep", () => {
  it("reads the gateway's field names and rejects rows without a stage", () => {
    expect(parseStep(EVENT)).toMatchObject({ stage: "router", decision: "small", latencyMs: 3 });
    expect(parseStep({ seq: 0 })).toBeNull();
    expect(parseStep("nonsense")).toBeNull();
  });
});

describe("hasTrace", () => {
  const failure = (status: number, code: string, requestId: string | null = "r"): ChatFailure => ({
    ok: false,
    status,
    code,
    requestId,
    latencyMs: 1,
    message: "m",
    param: null,
  });

  it("offers a trace for answers, guard blocks and model outages", () => {
    expect(hasTrace({ ok: true, requestId: "r" } as ChatSuccess)).toBe(true);
    expect(hasTrace(failure(400, "input_blocked"))).toBe(true);
    expect(hasTrace(failure(502, "provider_unavailable"))).toBe(true);
  });

  it.each([
    [401, "invalid_api_key"],
    [422, "invalid_request"],
    [429, "rate_limit_exceeded"],
    [500, "internal_error"],
  ])("offers none for a %i %s, which records nothing", (status, code) => {
    expect(hasTrace(failure(status, code))).toBe(false);
  });

  it("offers none without a request id", () => {
    expect(hasTrace(failure(0, "network_error", null))).toBe(false);
    expect(hasTrace({ ok: true, requestId: null } as ChatSuccess)).toBe(false);
  });
});

describe("describeStep", () => {
  it("names the reason and the probability", () => {
    expect(describeStep(step())).toBe("judge_easy · p(easy) 0.87");
  });

  it("summarises hidden values, the model, tokens and a failover", () => {
    const text = describeStep(
      step({
        model: "mock-small",
        promptTokens: 8,
        completionTokens: 11,
        detail: { reason: "ok", pii: { email: 1 }, fallback: true },
      }),
    );

    expect(text).toBe("개인정보 email 1 · mock-small · 토큰 8+11 · 대체 응답");
  });

  it("shows a dash when there is nothing to add", () => {
    expect(describeStep(step({ detail: { reason: "ok" } }))).toBe("-");
  });

  it("labels the known stages and passes unknown ones through", () => {
    expect(stageLabel("output_guard")).toBe("출력 가드");
    expect(stageLabel("output_safety")).toBe("출력 안전 판정");
    expect(stageLabel("retrieval")).toBe("문서 검색");
    expect(stageLabel("later_stage")).toBe("later_stage");
  });
});

describe("fetchTrace", () => {
  it("asks for the request with the key and returns its stages", async () => {
    const { impl, calls } = answering(
      new Response(JSON.stringify({ request_id: "a b", events: [EVENT, { bad: 1 }] }), { status: 200 }),
    );

    const result = await fetchTrace("k", "a b", impl);

    expect(calls[0].url).toBe("/v1/traces/a%20b");
    expect(calls[0].init.headers).toEqual({ Authorization: "Bearer k" });
    expect(result.ok && result.steps.map((s) => s.stage)).toEqual(["router"]);
  });

  it.each([
    [404, "{}", "이 키로 볼 수 있는 기록이 없습니다."],
    [500, "{}", "기록을 가져오지 못했습니다 (HTTP 500)."],
    [200, "not json", "기록 응답을 해석하지 못했습니다."],
    [200, "{}", "기록 응답을 해석하지 못했습니다."],
  ])("turns HTTP %i with %s into a message", async (status, body, message) => {
    const { impl } = answering(new Response(body, { status }));
    expect(await fetchTrace("k", "r", impl)).toEqual({ ok: false, message });
  });

  it("turns a lost connection into a message", async () => {
    const { impl } = answering(new TypeError("Failed to fetch"));
    expect(await fetchTrace("k", "r", impl)).toEqual({
      ok: false,
      message: "게이트웨이에 연결하지 못했습니다.",
    });
  });
});

describe("completeFromTrace", () => {
  const live = {
    ok: true,
    requestId: "r1",
    info: { live: true, costUsd: null, baselineUsd: null, outputGuard: null },
  } as unknown as ChatSuccess;
  const events = [
    { seq: 0, stage: "judge", decision: "easy", cost_usd: 0.00001, detail: {} },
    { seq: 1, stage: "provider", decision: "ok", cost_usd: 0.00002, detail: { baseline_cost_usd: 0.0001 } },
    { seq: 2, stage: "output_guard", decision: "mask", cost_usd: null, detail: {} },
  ];

  /** Answers with each response in turn; the last one is repeated. */
  function inTurn(...responses: (() => Response)[]) {
    let calls = 0;
    const waits: number[] = [];
    const impl = (async () => responses[Math.min(calls++, responses.length - 1)]()) as typeof fetch;
    const options = { fetchImpl: impl, wait: async (ms: number) => void waits.push(ms) };
    return { options, calls: () => calls, waits };
  }
  const found = () => new Response(JSON.stringify({ events }), { status: 200 });
  const missing = () => new Response("{}", { status: 404 });

  it("fills in cost, baseline and the guard's verdict", async () => {
    const trace = inTurn(found);

    const outcome = await completeFromTrace("k", live, trace.options);

    expect(outcome.info).toMatchObject({ traced: true, baselineUsd: 0.0001, outputGuard: "mask" });
    expect(outcome.info.costUsd).toBeCloseTo(0.00003);
    expect(trace.calls()).toBe(1);
  });

  it("tries again while the trace is not written yet", async () => {
    const trace = inTurn(missing, missing, found);

    const outcome = await completeFromTrace("k", live, trace.options);

    expect(outcome.info.traced).toBe(true);
    expect(trace.calls()).toBe(3);
    expect(trace.waits).toEqual([200, 200]);
  });

  it("leaves the unknown unknown when the trace cannot be read", async () => {
    const trace = inTurn(missing);

    const outcome = await completeFromTrace("k", live, trace.options);

    expect(outcome).toBe(live);
    expect(trace.calls()).toBe(5);
  });
});

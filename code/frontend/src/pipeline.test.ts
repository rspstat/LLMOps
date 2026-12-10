import { describe, expect, it } from "vitest";
import { describeFailure } from "./format";
import { describePipeline } from "./pipeline";
import type { ChatFailure, ChatSuccess } from "./types";

const BASE = { requestId: "r", latencyMs: 420 };

describe("refusals before the pipeline", () => {
  it.each(["rate_limit_exceeded", "budget_exceeded", "budget_unavailable"])(
    "says that %s happened at the door, and explains it",
    (code) => {
      const view = describePipeline(
        { ok: false, status: 429, ...BASE, code, message: "m", param: null },
        false,
      );
      expect(view.notice).toBe(`게이트웨이 입구에서 거절됨 (${code})`);
      expect(view.nodes.every((node) => node.status === "skipped")).toBe(true);
      expect(describeFailure(code)).toBeTruthy();
    },
  );

  it("has nothing to add about other codes", () => {
    expect(describeFailure("input_blocked")).toBeNull();
  });
});

function answered(overrides: Partial<ChatSuccess["info"]> = {}, model = "qwen3.7-flash"): ChatSuccess {
  return {
    ok: true,
    status: 200,
    ...BASE,
    content: "x",
    truncated: false,
    model,
    promptTokens: 1,
    completionTokens: 1,
    info: {
      route: "small",
      reason: "judge_easy",
      pEasy: 1,
      fallback: false,
      costUsd: 0.1,
      baselineUsd: null,
      piiMasked: 0,
      outputGuard: "allow",
      ...overrides,
    },
  };
}

function failed(status: number, code: string): ChatFailure {
  return { ok: false, ...BASE, status, code, message: "m", param: null };
}

const statuses = (view: ReturnType<typeof describePipeline>) => view.nodes.map((n) => n.status);

describe("describePipeline", () => {
  it("shows five idle stages before anything was sent", () => {
    const view = describePipeline(null, false);

    expect(view.nodes.map((n) => n.id)).toEqual(["guard", "router", "model", "output", "response"]);
    expect(statuses(view)).toEqual(["idle", "idle", "idle", "idle", "idle"]);
    expect(view.flowing).toBe(false);
    expect(view.notice).toBeNull();
  });

  it("makes the light flow while a request is in flight, whatever came before", () => {
    const view = describePipeline(answered(), true);

    expect(view.flowing).toBe(true);
    expect(statuses(view)).toEqual(["idle", "idle", "idle", "idle", "idle"]);
  });

  it("marks every stage ok and names the route, the model and the latency", () => {
    const view = describePipeline(answered({ route: "frontier" }, "qwen3.8-max"), false);

    expect(statuses(view)).toEqual(["ok", "ok", "ok", "ok", "ok"]);
    expect(view.nodes[1]).toMatchObject({ caption: "상용 모델", route: "frontier" });
    expect(view.nodes[2]).toMatchObject({ caption: "qwen3.8-max", route: "frontier" });
    expect(view.nodes[3].caption).toBe("통과");
    expect(view.nodes[4].caption).toBe("420 ms");
    expect(view.detour).toBe(false);
  });

  it("flags the model stage and the detour when another model answered", () => {
    const view = describePipeline(answered({ fallback: true }, "qwen3.8-max"), false);

    expect(statuses(view)).toEqual(["ok", "ok", "warn", "ok", "ok"]);
    expect(view.nodes[1].route).toBe("small"); // what the router chose
    expect(view.nodes[2].caption).toBe("qwen3.8-max"); // who actually answered
    expect(view.detour).toBe(true);
  });

  it("does not invent a route when the headers did not carry one", () => {
    const view = describePipeline(answered({ route: null }), false);

    expect(view.nodes[1].caption).toBe("-");
    expect(view.nodes[1].route).toBeUndefined();
  });

  it("says how many values the input guard hid", () => {
    const view = describePipeline(answered({ piiMasked: 2 }), false);

    expect(view.nodes[0]).toMatchObject({ status: "ok", caption: "2개 가림" });
  });

  it.each([
    ["mask", "warn", "일부 가림"],
    ["block", "error", "답 차단"],
    [null, "skipped", "꺼짐"],
  ] as const)("shows the output guard verdict %s", (outputGuard, status, caption) => {
    const view = describePipeline(answered({ outputGuard }), false);

    expect(view.nodes[3]).toMatchObject({ id: "output", status, caption });
  });

  it("stops at the guard for a blocked input", () => {
    const view = describePipeline(failed(400, "input_blocked"), false);

    expect(statuses(view)).toEqual(["error", "skipped", "skipped", "skipped", "skipped"]);
    expect(view.nodes[0].caption).toBe("차단");
    expect(view.notice).toBeNull();
  });

  it("fails at the model when every provider failed", () => {
    const view = describePipeline(failed(502, "provider_unavailable"), false);

    expect(statuses(view)).toEqual(["ok", "ok", "error", "skipped", "skipped"]);
  });

  it.each([
    [401, "invalid_api_key"],
    [422, "invalid_request"],
    [404, "not_found"],
  ])("says a %i %s was refused at the door and skips every stage", (status, code) => {
    const view = describePipeline(failed(status, code), false);

    expect(statuses(view)).toEqual(["skipped", "skipped", "skipped", "skipped", "skipped"]);
    expect(view.notice).toContain("입구에서 거절");
    expect(view.notice).toContain(code);
  });

  it("does not call the output guard off when a live answer's verdict is unknown", () => {
    const caption = (info: Partial<ChatSuccess["info"]>) =>
      describePipeline(answered({ outputGuard: null, ...info }), false).nodes[3].caption;

    expect(caption({ live: true })).toBe("확인 못 함");
    expect(caption({ live: true, traced: true })).toBe("꺼짐");
    expect(caption({})).toBe("꺼짐");
  });

  it("marks the model when a streamed answer broke off", () => {
    const view = describePipeline(failed(200, "stream_interrupted"), false);

    expect(statuses(view)).toEqual(["ok", "ok", "error", "skipped", "warn"]);
    expect(view.nodes[2].caption).toBe("답이 끊김");
    expect(describeFailure("stream_interrupted")).toBeTruthy();
  });

  it("reports a lost connection differently from a refusal", () => {
    const view = describePipeline(failed(0, "network_error"), false);

    expect(statuses(view)).toEqual(["skipped", "skipped", "skipped", "skipped", "skipped"]);
    expect(view.notice).toContain("연결하지 못했습니다");
  });

  it("does not call an unexpected server error a refusal at the door", () => {
    const view = describePipeline(failed(500, "internal_error"), false);

    expect(view.notice).toContain("처리 중 오류");
    expect(view.notice).not.toContain("입구");
  });
});

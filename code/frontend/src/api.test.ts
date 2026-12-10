import { describe, expect, it } from "vitest";
import { parseRouteInfo, sendChat } from "./api";

function fakeFetch(response: Response | Error) {
  const calls: { url: string; init: RequestInit }[] = [];
  const impl = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    if (response instanceof Error) throw response;
    return response;
  }) as unknown as typeof fetch;
  return { impl, calls };
}

function ticker(...times: number[]) {
  const queue = [...times];
  return () => queue.shift() ?? 0;
}

const OK_BODY = {
  id: "chatcmpl-abc",
  model: "qwen3.7-flash",
  choices: [{ index: 0, message: { role: "assistant", content: "Paris" }, finish_reason: "stop" }],
  usage: { prompt_tokens: 24, completion_tokens: 1, total_tokens: 25 },
};

const OK_HEADERS = {
  "X-Request-ID": "abc123",
  "X-LLMOps-Route": "small",
  "X-LLMOps-Route-Reason": "judge_easy",
  "X-LLMOps-P-Easy": "1.0000",
  "X-LLMOps-Fallback": "false",
  "X-LLMOps-Cost-USD": "0.00002080",
  "X-LLMOps-Baseline-Cost-USD": "0.00006200",
};

describe("parseRouteInfo", () => {
  it("reads every gateway header", () => {
    const info = parseRouteInfo(new Headers(OK_HEADERS));

    expect(info).toEqual({
      route: "small",
      reason: "judge_easy",
      pEasy: 1,
      fallback: false,
      costUsd: 0.0000208,
      baselineUsd: 0.000062,
      piiMasked: 0,
      outputGuard: null,
    });
  });

  it("reads what the guards did", () => {
    const info = parseRouteInfo(
      new Headers({ ...OK_HEADERS, "X-LLMOps-PII-Masked": "2", "X-LLMOps-Output-Guard": "mask" }),
    );

    expect(info).toMatchObject({ piiMasked: 2, outputGuard: "mask" });
  });

  it("treats missing or malformed values as unknown instead of guessing", () => {
    const info = parseRouteInfo(
      new Headers({ "X-LLMOps-Route": "huge", "X-LLMOps-P-Easy": "abc", "X-LLMOps-Cost-USD": "" }),
    );

    expect(info).toEqual({
      route: null,
      reason: null,
      pEasy: null,
      fallback: false,
      costUsd: null,
      baselineUsd: null,
      piiMasked: 0,
      outputGuard: null,
    });
  });

  it("reports a fallback only for the exact value true", () => {
    expect(parseRouteInfo(new Headers({ "X-LLMOps-Fallback": "true" })).fallback).toBe(true);
    expect(parseRouteInfo(new Headers({ "X-LLMOps-Fallback": "TRUE" })).fallback).toBe(false);
  });
});

describe("sendChat", () => {
  it("posts an OpenAI-style request with the Bearer key and returns the parsed answer", async () => {
    const { impl, calls } = fakeFetch(
      new Response(JSON.stringify(OK_BODY), { status: 200, headers: OK_HEADERS }),
    );

    const outcome = await sendChat("secret-key", "capital of France?", {
      fetchImpl: impl,
      now: ticker(100, 350),
    });

    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("/v1/chat/completions");
    const headers = calls[0].init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer secret-key");
    expect(JSON.parse(calls[0].init.body as string)).toEqual({
      messages: [{ role: "user", content: "capital of France?" }],
      max_tokens: 512,
      stream: true,
      stream_options: { include_usage: true },
    });
    expect(outcome).toMatchObject({
      ok: true,
      status: 200,
      requestId: "abc123",
      latencyMs: 250,
      content: "Paris",
      model: "qwen3.7-flash",
      promptTokens: 24,
      completionTokens: 1,
    });
    expect(outcome.ok && outcome.info.route).toBe("small");
  });

  it("surfaces the gateway's error code, message and param", async () => {
    const body = {
      error: { message: "messages: List should have at least 1 item", type: "invalid_request_error", param: "messages", code: "invalid_request" },
    };
    const { impl } = fakeFetch(
      new Response(JSON.stringify(body), { status: 422, headers: { "X-Request-ID": "r1" } }),
    );

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({
      ok: false,
      status: 422,
      requestId: "r1",
      code: "invalid_request",
      param: "messages",
    });
  });

  it("reports a 401 without claiming anything about the key", async () => {
    const body = { error: { message: "Invalid or missing API key", type: "invalid_request_error", param: null, code: "invalid_api_key" } };
    const { impl } = fakeFetch(new Response(JSON.stringify(body), { status: 401 }));

    const outcome = await sendChat("wrong", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({ ok: false, status: 401, code: "invalid_api_key", param: null });
  });

  it("turns a network failure into a failure outcome instead of throwing", async () => {
    const { impl } = fakeFetch(new TypeError("Failed to fetch"));

    const outcome = await sendChat("k", "x", { fetchImpl: impl, now: ticker(0, 12) });

    expect(outcome).toMatchObject({ ok: false, status: 0, code: "network_error", latencyMs: 12 });
    // The exact text: these messages were once saved garbled and no test noticed.
    expect(outcome).toMatchObject({ message: "게이트웨이에 연결하지 못했습니다." });
  });

  it("handles a non-JSON error page", async () => {
    const { impl } = fakeFetch(new Response("<html>Bad gateway</html>", { status: 502 }));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({
      ok: false,
      status: 502,
      code: "invalid_response",
      message: "게이트웨이의 응답을 해석하지 못했습니다.",
    });
  });

  it("falls back to a generic code when an error body has no error object", async () => {
    const { impl } = fakeFetch(new Response(JSON.stringify({ detail: "nope" }), { status: 500 }));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({ ok: false, status: 500, code: "http_error", message: "HTTP 500" });
  });

  it.each([
    ["length", true],
    ["stop", false],
    ["content_filter", false],
  ])("says whether the answer stopped at the token limit (%s)", async (reason, truncated) => {
    const body = {
      ...OK_BODY,
      choices: [{ index: 0, message: { role: "assistant", content: "x" }, finish_reason: reason }],
    };
    const { impl } = fakeFetch(new Response(JSON.stringify(body), { status: 200 }));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome.ok && outcome.truncated).toBe(truncated);
  });

  it("rejects a 200 response that has no answer", async () => {
    const { impl } = fakeFetch(new Response(JSON.stringify({ choices: [] }), { status: 200 }));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({
      ok: false,
      status: 200,
      code: "invalid_response",
      message: "응답에 답변이 없습니다.",
    });
  });

  it("keeps the fallback flag from the headers", async () => {
    const { impl } = fakeFetch(
      new Response(JSON.stringify(OK_BODY), {
        status: 200,
        headers: { ...OK_HEADERS, "X-LLMOps-Fallback": "true" },
      }),
    );

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome.ok && outcome.info.fallback).toBe(true);
    // Shown to the reader as sent: the gateway's own headers and nothing else.
    const shown = outcome.ok ? (outcome.headers ?? []) : [];
    expect(shown).toContainEqual(["x-llmops-fallback", "true"]);
    expect(shown).toContainEqual(["x-request-id", "abc123"]);
    expect(shown.map(([name]) => name)).not.toContain("content-type");
  });
});

/** An event-stream response that hands over `pieces` one read at a time. */
function stream(pieces: Uint8Array[], headers: Record<string, string> = {}, fail = false) {
  const queue = [...pieces];
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      const next = queue.shift();
      if (next) controller.enqueue(next);
      else if (fail) controller.error(new TypeError("connection lost"));
      else controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream; charset=utf-8", ...headers },
  });
}

const bytes = (text: string) => new TextEncoder().encode(text);
const data = (value: unknown) => `data: ${JSON.stringify(value)}\n\n`;
const delta = (content: string, finish: string | null = null) =>
  data({ model: "m1", choices: [{ index: 0, delta: { content }, finish_reason: finish }] });
const END = delta("", "stop") + data({ model: "m1", choices: [], usage: { prompt_tokens: 7, completion_tokens: 3 } });
const DONE = "data: [DONE]\n\n";

describe("sendChat with a stream", () => {
  it("shows the text as it arrives and returns the whole answer", async () => {
    const seen: string[] = [];
    const { impl } = fakeFetch(
      stream([bytes(delta("파리")), bytes(delta("입니다") + END), bytes(DONE)], {
        ...OK_HEADERS,
        "X-LLMOps-Stream": "live",
      }),
    );

    const outcome = await sendChat("k", "x", {
      fetchImpl: impl,
      now: ticker(100, 140, 900),
      onText: (text) => seen.push(text),
    });

    expect(seen).toEqual(["파리", "파리입니다"]);
    expect(outcome).toMatchObject({
      ok: true,
      content: "파리입니다",
      model: "m1",
      promptTokens: 7,
      completionTokens: 3,
      truncated: false,
      firstTextMs: 40,
      latencyMs: 800,
      requestId: "abc123",
      info: { route: "small", live: true },
    });
  });

  it("puts together events and characters cut anywhere", async () => {
    const whole = bytes(delta("가나다라 😀") + END + DONE);
    const cut = Array.from({ length: whole.length }, (_, i) => whole.slice(i, i + 1));
    const { impl } = fakeFetch(stream(cut));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({ ok: true, content: "가나다라 😀", promptTokens: 7 });
  });

  it("is not marked live when the gateway checked the whole answer first", async () => {
    const { impl } = fakeFetch(stream([bytes(delta("a") + END + DONE)], OK_HEADERS));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome.ok && outcome.info.live).toBeUndefined();
    expect(outcome.ok && outcome.info.costUsd).toBe(0.0000208);
  });

  it("says that the output guard ended an answer", async () => {
    const { impl } = fakeFetch(stream([bytes(delta("앞부분") + delta("", "content_filter") + DONE)]));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({ ok: true, content: "앞부분", filtered: true });
  });

  it("keeps what had arrived when the gateway reports the model broke off", async () => {
    const broke = data({ error: { message: "The model's answer was cut off", code: "stream_interrupted" } });
    const { impl } = fakeFetch(stream([bytes(delta("절반") + broke + DONE)]));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({
      ok: false,
      code: "stream_interrupted",
      message: "The model's answer was cut off",
      partial: "절반",
    });
  });

  it.each([true, false])("does not call an unfinished answer complete (error: %s)", async (fail) => {
    const { impl } = fakeFetch(stream([bytes(delta("절반"))], {}, fail));

    const outcome = await sendChat("k", "x", { fetchImpl: impl });

    expect(outcome).toMatchObject({
      ok: false,
      code: "stream_interrupted",
      message: "답이 끝나기 전에 연결이 끊겼습니다.",
      partial: "절반",
    });
  });
});

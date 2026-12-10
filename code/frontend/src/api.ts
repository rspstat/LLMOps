import type { ChatFailure, ChatOutcome, GuardAction, Route, RouteInfo } from "./types";

const CHAT_URL = "/v1/chat/completions";
// Bounds what one request from the page can cost, while leaving room for a formatted answer.
export const CHAT_MAX_TOKENS = 512;

export interface SendOptions {
  fetchImpl?: typeof fetch;
  now?: () => number;
  signal?: AbortSignal;
  /** Called with the answer so far each time more of it arrives. */
  onText?: (text: string) => void;
}

function parseNumber(value: string | null): number | null {
  if (value === null || value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function parseAction(value: string | null): GuardAction | null {
  return value === "allow" || value === "mask" || value === "block" ? value : null;
}

export function parseRouteInfo(headers: Headers): RouteInfo {
  const route = headers.get("X-LLMOps-Route");
  return {
    route: route === "small" || route === "frontier" ? (route as Route) : null,
    reason: headers.get("X-LLMOps-Route-Reason"),
    pEasy: parseNumber(headers.get("X-LLMOps-P-Easy")),
    fallback: headers.get("X-LLMOps-Fallback") === "true",
    costUsd: parseNumber(headers.get("X-LLMOps-Cost-USD")),
    baselineUsd: parseNumber(headers.get("X-LLMOps-Baseline-Cost-USD")),
    piiMasked: parseNumber(headers.get("X-LLMOps-PII-Masked")) ?? 0,
    outputGuard: parseAction(headers.get("X-LLMOps-Output-Guard")),
    ...(headers.get("X-LLMOps-Stream") === "live" ? { live: true } : {}),
  };
}

/** The headers the gateway adds itself, as received (`Headers` lower-cases the names). */
function gatewayHeaders(headers: Headers): [string, string][] {
  return [...headers].filter(([name]) => name.startsWith("x-llmops-") || name === "x-request-id");
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function failure(
  base: { status: number; requestId: string | null; latencyMs: number },
  code: string,
  message: string,
  param: string | null = null,
): ChatFailure {
  return { ok: false, ...base, code, message, param };
}

/** The `data:` payloads of a server-sent event stream, as they arrive. */
async function* sseData(body: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = done ? "" : (lines.pop() ?? "");
      for (const line of lines) {
        if (line.startsWith("data:")) yield line.slice(5).trim();
      }
      if (done) return;
    }
  } finally {
    reader.releaseLock();
  }
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/** A 200 answer sent as OpenAI-style chunks. Complete only if a finish reason arrived. */
async function readStream(
  response: Response,
  body: ReadableStream<Uint8Array>,
  elapsed: () => number,
  onText?: (text: string) => void,
): Promise<ChatOutcome> {
  let content = "";
  let model = "?";
  let finish: string | null = null;
  let promptTokens = 0;
  let completionTokens = 0;
  let firstTextMs: number | null = null;
  let broken: { code: string; message: string } | null = null;

  try {
    for await (const data of sseData(body)) {
      if (data === "[DONE]") break;
      const event = parseJson(data);
      if (!isRecord(event)) continue;
      if (isRecord(event.error)) {
        broken = {
          code: typeof event.error.code === "string" ? event.error.code : "stream_interrupted",
          message: typeof event.error.message === "string" ? event.error.message : "",
        };
        continue;
      }
      if (typeof event.model === "string") model = event.model;
      if (isRecord(event.usage)) {
        if (typeof event.usage.prompt_tokens === "number") promptTokens = event.usage.prompt_tokens;
        if (typeof event.usage.completion_tokens === "number") {
          completionTokens = event.usage.completion_tokens;
        }
      }
      const choice = Array.isArray(event.choices) ? event.choices[0] : null;
      if (!isRecord(choice)) continue;
      const piece = isRecord(choice.delta) ? choice.delta.content : null;
      if (typeof piece === "string" && piece !== "") {
        firstTextMs ??= elapsed();
        content += piece;
        onText?.(content);
      }
      if (typeof choice.finish_reason === "string") finish = choice.finish_reason;
    }
  } catch {
    // The connection dropped; whether the answer was complete is decided below.
  }

  const base = {
    status: response.status,
    requestId: response.headers.get("X-Request-ID"),
    latencyMs: elapsed(),
  };
  if (broken || finish === null) {
    const code = broken?.code ?? "stream_interrupted";
    const message = broken?.message || "답이 끝나기 전에 연결이 끊겼습니다.";
    return { ...failure(base, code, message), partial: content };
  }
  return {
    ok: true,
    ...base,
    content,
    truncated: finish === "length",
    model,
    promptTokens,
    completionTokens,
    info: parseRouteInfo(response.headers),
    headers: gatewayHeaders(response.headers),
    firstTextMs,
    ...(finish === "content_filter" ? { filtered: true } : {}),
  };
}

/** Send one chat request. Never throws: every problem comes back as a `ChatFailure`. */
export async function sendChat(
  apiKey: string,
  prompt: string,
  options: SendOptions = {},
): Promise<ChatOutcome> {
  const doFetch = options.fetchImpl ?? fetch;
  const now = options.now ?? (() => performance.now());
  const started = now();

  let response: Response;
  try {
    response = await doFetch(CHAT_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` },
      body: JSON.stringify({
        messages: [{ role: "user", content: prompt }],
        max_tokens: CHAT_MAX_TOKENS,
        // Shown as it arrives. Errors still come back as plain JSON.
        stream: true,
        stream_options: { include_usage: true },
      }),
      signal: options.signal,
    });
  } catch {
    const base = { status: 0, requestId: null, latencyMs: Math.round(now() - started) };
    return failure(base, "network_error", "게이트웨이에 연결하지 못했습니다.");
  }

  const type = response.headers.get("Content-Type") ?? "";
  if (response.ok && response.body && type.startsWith("text/event-stream")) {
    const elapsed = () => Math.round(now() - started);
    return readStream(response, response.body, elapsed, options.onText);
  }

  const base = {
    status: response.status,
    requestId: response.headers.get("X-Request-ID"),
    latencyMs: Math.round(now() - started),
  };

  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return failure(base, "invalid_response", "게이트웨이의 응답을 해석하지 못했습니다.");
  }

  if (!response.ok) {
    const error = isRecord(body) && isRecord(body.error) ? body.error : null;
    return failure(
      base,
      typeof error?.code === "string" ? error.code : "http_error",
      typeof error?.message === "string" ? error.message : `HTTP ${response.status}`,
      typeof error?.param === "string" ? error.param : null,
    );
  }

  if (!isRecord(body)) {
    return failure(base, "invalid_response", "응답에 답변이 없습니다.");
  }
  const choice = Array.isArray(body.choices) ? body.choices[0] : null;
  const message = isRecord(choice) && isRecord(choice.message) ? choice.message : null;
  if (!message || typeof message.content !== "string") {
    return failure(base, "invalid_response", "응답에 답변이 없습니다.");
  }
  const usage = isRecord(body.usage) ? body.usage : null;

  return {
    ok: true,
    ...base,
    content: message.content,
    truncated: isRecord(choice) && choice.finish_reason === "length",
    model: typeof body.model === "string" ? body.model : "?",
    promptTokens: typeof usage?.prompt_tokens === "number" ? usage.prompt_tokens : 0,
    completionTokens: typeof usage?.completion_tokens === "number" ? usage.completion_tokens : 0,
    info: parseRouteInfo(response.headers),
    headers: gatewayHeaders(response.headers),
  };
}

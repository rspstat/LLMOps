export type Route = "small" | "frontier";
export type GuardAction = "allow" | "mask" | "block";

/** What the gateway says about its own decision, read from the `X-LLMOps-*` response headers. */
export interface RouteInfo {
  route: Route | null; // what the router chose
  reason: string | null; // category only, e.g. "judge_easy" or "keyword"
  pEasy: number | null; // only when a judge was consulted
  fallback: boolean; // true when a different provider answered than the router chose
  costUsd: number | null; // judge call + every provider attempt
  baselineUsd: number | null; // the same answer priced on the frontier model alone
  piiMasked: number; // values hidden from the models (0 when none)
  outputGuard: GuardAction | null; // what the output guard did; null when it is switched off
  // A live stream's headers go out before the answer ends, without cost or the guard's verdict.
  live?: boolean;
  traced?: boolean; // those two were then read from the request's trace
}

interface OutcomeBase {
  status: number; // 0 = the request never got an HTTP response
  requestId: string | null;
  latencyMs: number;
}

export interface ChatSuccess extends OutcomeBase {
  ok: true;
  content: string;
  truncated: boolean; // the answer stopped at the token limit
  model: string;
  promptTokens: number;
  completionTokens: number;
  info: RouteInfo;
  headers?: [string, string][]; // the gateway's own response headers, for showing them as sent
  firstTextMs?: number | null; // streamed answers: when the first text arrived
  filtered?: boolean; // streamed answers: the output guard ended it
}

export interface ChatFailure extends OutcomeBase {
  ok: false;
  code: string; // the gateway's `error.code`, or a client-side code such as "network_error"
  message: string;
  param: string | null;
  partial?: string; // text that had arrived before a streamed answer broke off
}

export type ChatOutcome = ChatSuccess | ChatFailure;

export interface HistoryEntry {
  id: number;
  prompt: string;
  outcome: ChatOutcome;
}

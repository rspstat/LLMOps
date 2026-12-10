export function formatCost(usd: number | null): string {
  return usd === null ? "-" : `$${usd.toFixed(6)}`;
}

/** A cost difference with its sign, e.g. "$0.000123" or "-$0.000020". */
export function formatSaved(usd: number): string {
  const sign = usd < 0 ? "-" : "";
  return `${sign}$${Math.abs(usd).toFixed(6)}`;
}

export function formatPercent(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

export function formatPEasy(p: number | null): string {
  return p === null ? "-" : p.toFixed(4);
}

export function formatLatency(ms: number): string {
  return `${ms} ms`;
}

const REASONS: Record<string, string> = {
  judge_easy: "판정기가 쉬운 질문으로 판단해 소형 모델로 보냄",
  judge_hard: "판정기가 어려운 질문으로 판단해 상용 모델로 보냄",
  promoted_low_confidence: "판정은 쉬움이지만 확신이 임계값 미만이라 상용 모델로 승격",
  judge_unavailable: "판정기 호출이 실패해 규칙 결과를 사용",
  keyword: "어려운 작업 키워드가 있어 상용 모델로 보냄",
  long_prompt: "프롬프트가 길어 상용 모델로 보냄",
  default_small: "규칙에 걸리지 않아 기본값인 소형 모델로 보냄",
};

export function describeReason(reason: string | null): string {
  if (reason === null) return "-";
  return REASONS[reason] ?? reason;
}

const FAILURES: Record<string, string> = {
  rate_limit_exceeded: "분당 요청 한도를 넘었습니다. 잠시 뒤에 다시 보내세요.",
  budget_exceeded:
    "설정한 예산 상한에 닿아 모델을 부르지 않고 거절했습니다. 사용량과 풀리는 시각은 대시보드에서 볼 수 있습니다.",
  budget_unavailable: "사용한 금액을 확인하지 못해 요청을 거절했습니다.",
  stream_interrupted: "답을 보내는 도중에 끊겼습니다. 받은 부분까지만 보여 줍니다.",
};

/** A plain explanation of a refusal, where the code alone does not say enough. */
export function describeFailure(code: string): string | null {
  return FAILURES[code] ?? null;
}

export const ROUTE_LABEL = { small: "소형 모델", frontier: "상용 모델" } as const;

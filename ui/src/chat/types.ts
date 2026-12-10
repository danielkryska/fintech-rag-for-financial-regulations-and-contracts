import type { StreamOutcome, StreamUsage } from "../api/types";

export interface Citation {
  n: number;
  chunkId: string;
}

export type FeedbackRating = "up" | "down";

export interface ChatExchange {
  id: string;
  msgId: string | null;
  question: string;
  answer: string;
  citations: Citation[];
  streaming: boolean;
  status: string | null;
  outcome: StreamOutcome | null;
  usage: StreamUsage | null;
  error: { code: string; message: string | null } | null;
  budgetExhausted: boolean;
  stopped: boolean;
  feedback: FeedbackRating | null;
}

// GET /chunks/{chunkId} has no generated contract yet: the backend chunk-read
// and feedback routes are outstanding dependencies. Keep the shape minimal until
// the backend contract publishes it.
export interface ChunkPassage {
  chunkId: string;
  text: string;
  title?: string | null;
  pageStart?: number | null;
  pageEnd?: number | null;
}

export type AnswerStyle =
  | "normal"
  | "insufficient"
  | "retrieval-only"
  | "denied"
  | "cancelled"
  | "error";

export function answerStyle(exchange: ChatExchange): AnswerStyle {
  if (exchange.error) {
    return "error";
  }
  if (exchange.outcome === "insufficientContext") {
    return "insufficient";
  }
  if (
    exchange.outcome === "retrievalOnly" ||
    exchange.status === "retrieval_only"
  ) {
    return "retrieval-only";
  }
  if (exchange.outcome === "denied") {
    return "denied";
  }
  if (exchange.outcome === "cancelled" || exchange.stopped) {
    return "cancelled";
  }
  return "normal";
}

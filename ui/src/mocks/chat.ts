import { HttpResponse, http } from "msw";
import type {
  ChatTurn,
  Feedback,
  QuestionAccepted,
  QuestionRequest,
  StreamEvent,
  StreamUsage,
} from "../api/types";
import { API_BASE_URL, EDGE_BASE_URL } from "../config";
import { decodeClaims } from "./state";

const MAX_QUESTION_CHARS = 2000;
const MAX_CHAT_TURNS = 6;
const REASON_PATTERN = /^[A-Z][A-Z0-9_]*$/;

const ANSWER_TOKENS = [
  "The supplier is not liable for indirect losses",
  " under clause 12.3 of the service agreement.",
];

const CHUNK_TEXT =
  "The supplier is not liable for indirect or consequential losses under clause 12.3 of the service agreement.";

export interface ChatMockRecord {
  msgId: string;
  userId: string;
  question: string;
  chatContext: ChatTurn[];
  fileIds: string[];
  cancelled: boolean;
}

let lastRecord: ChatMockRecord | null = null;
let feedbackRecords: Feedback[] = [];
let nextMsg = 1;

export function resetChatMockState(): void {
  lastRecord = null;
  feedbackRecords = [];
  nextMsg = 1;
}

export function lastChatMockRecord(): ChatMockRecord | null {
  return lastRecord;
}

export function getChatMockFeedback(): Feedback[] {
  return feedbackRecords.map((entry) => ({ ...entry }));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isChatTurn(value: unknown): value is ChatTurn {
  return (
    isRecord(value) &&
    (value.role === "user" || value.role === "assistant") &&
    typeof value.text === "string"
  );
}

export function isQuestionRequest(value: unknown): value is QuestionRequest {
  if (!isRecord(value)) {
    return false;
  }
  if (
    typeof value.question !== "string" ||
    value.question.length < 1 ||
    value.question.length > MAX_QUESTION_CHARS
  ) {
    return false;
  }
  if (
    !Array.isArray(value.chatContext) ||
    value.chatContext.length > MAX_CHAT_TURNS ||
    !value.chatContext.every(isChatTurn)
  ) {
    return false;
  }
  if (value.fileIds !== undefined) {
    if (
      !Array.isArray(value.fileIds) ||
      !value.fileIds.every(
        (item) =>
          typeof item === "string" && item.length >= 1 && item.length <= 64,
      )
    ) {
      return false;
    }
  }
  return true;
}

function isFeedback(value: unknown): value is Feedback {
  if (!isRecord(value)) {
    return false;
  }
  if (typeof value.msgId !== "string" || value.msgId.length === 0) {
    return false;
  }
  if (value.rating !== "up" && value.rating !== "down") {
    return false;
  }
  const reason = value.reasonCode;
  if (reason !== undefined && reason !== null) {
    if (
      typeof reason !== "string" ||
      reason.length > 64 ||
      !REASON_PATTERN.test(reason)
    ) {
      return false;
    }
  }
  if (value.rating === "down" && (reason === undefined || reason === null)) {
    return false;
  }
  return true;
}

export function streamEvent(
  msgId: string,
  seq: number,
  fields: Partial<StreamEvent>,
): StreamEvent {
  return {
    msgId,
    seq,
    type: "status",
    status: null,
    text: null,
    n: null,
    chunkId: null,
    outcome: null,
    usage: null,
    code: null,
    message: null,
    ...fields,
  };
}

function answeredEvents(msgId: string): StreamEvent[] {
  const usage: StreamUsage = {
    tokensIn: 120,
    tokensOut: 24,
    model: "local-test-double",
    costUsd: 0,
  };
  return [
    streamEvent(msgId, 1, { type: "status", status: "generating" }),
    ...ANSWER_TOKENS.map((text, index) =>
      streamEvent(msgId, index + 2, { type: "token", text }),
    ),
    streamEvent(msgId, 4, {
      type: "citation",
      n: 1,
      chunkId: "0000000000000001",
    }),
    streamEvent(msgId, 5, { type: "final", outcome: "answered", usage }),
  ];
}

function encodeFrame(event: StreamEvent): string {
  return `id: ${event.seq}-0\nevent: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
}

export function sseResponse(
  events: StreamEvent[],
  { open = false }: { open?: boolean } = {},
) {
  const encoder = new TextEncoder();
  const payload = events.map(encodeFrame).join("");
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      if (!open) {
        controller.close();
      }
    },
  });
  return new HttpResponse(stream, {
    status: 200,
    headers: {
      "content-type": "text/event-stream",
      "cache-control": "no-cache",
    },
  });
}

export function droppedSseResponse(events: StreamEvent[]) {
  const encoder = new TextEncoder();
  const payload = events.map(encodeFrame).join("");
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      // Let the client parse the frames it already has, then fail the body so
      // fetch-event-source reconnects instead of treating it as a clean end.
      window.setTimeout(() => {
        try {
          controller.error(new Error("stream dropped"));
        } catch {
          // The consumer already closed the body.
        }
      }, 25);
    },
  });
  return new HttpResponse(stream, {
    status: 200,
    headers: {
      "content-type": "text/event-stream",
      "cache-control": "no-cache",
    },
  });
}

function unauthorized(): Response {
  return HttpResponse.json({ message: "Unauthorized" }, { status: 401 });
}

function notFound(): Response {
  return HttpResponse.json({ message: "Not found" }, { status: 404 });
}

export const chatHandlers = [
  http.post(`${API_BASE_URL}/questions`, async ({ request }) => {
    const claims = decodeClaims(request.headers.get("authorization"));
    if (!claims) {
      return unauthorized();
    }
    const body: unknown = await request.json().catch(() => null);
    if (!isQuestionRequest(body)) {
      return HttpResponse.json(
        { message: "Invalid question." },
        { status: 400 },
      );
    }
    const msgId = `0192f3a4-5b6c-7d8e-9f00-${String(nextMsg).padStart(12, "0")}`;
    nextMsg += 1;
    lastRecord = {
      msgId,
      userId: claims.sub,
      question: body.question,
      chatContext: body.chatContext.map((turn) => ({ ...turn })),
      fileIds: [...(body.fileIds ?? [])],
      cancelled: false,
    };
    const accepted: QuestionAccepted = {
      msgId,
      streamUrl: `/stream/${msgId}`,
    };
    return HttpResponse.json(accepted, { status: 202 });
  }),

  http.get(`${EDGE_BASE_URL}/stream/:msgId`, ({ request, params }) => {
    const claims = decodeClaims(request.headers.get("authorization"));
    if (!claims) {
      return unauthorized();
    }
    const msgId = String(params.msgId);
    const record = lastRecord;
    if (!record || record.msgId !== msgId) {
      return notFound();
    }
    if (record.cancelled) {
      return sseResponse([
        streamEvent(msgId, 1, { type: "final", outcome: "cancelled" }),
      ]);
    }
    return sseResponse(answeredEvents(msgId));
  }),

  http.post(`${EDGE_BASE_URL}/stream/:msgId/cancel`, ({ request, params }) => {
    const claims = decodeClaims(request.headers.get("authorization"));
    if (!claims) {
      return unauthorized();
    }
    const msgId = String(params.msgId);
    if (lastRecord && lastRecord.msgId === msgId) {
      lastRecord = { ...lastRecord, cancelled: true };
    }
    return new HttpResponse(null, { status: 202 });
  }),

  http.get(`${API_BASE_URL}/chunks/:chunkId`, ({ request, params }) => {
    const claims = decodeClaims(request.headers.get("authorization"));
    if (!claims) {
      return unauthorized();
    }
    return HttpResponse.json({
      chunkId: String(params.chunkId),
      docId: "0192f3a4-5b6c-7d8e-9f00-112233445577",
      title: "Service agreement",
      pageStart: 12,
      pageEnd: 12,
      text: CHUNK_TEXT,
    });
  }),

  http.post(`${API_BASE_URL}/feedback`, async ({ request }) => {
    const claims = decodeClaims(request.headers.get("authorization"));
    if (!claims) {
      return unauthorized();
    }
    const body: unknown = await request.json().catch(() => null);
    if (!isFeedback(body)) {
      return HttpResponse.json(
        { message: "Invalid feedback." },
        { status: 400 },
      );
    }
    if (!lastRecord || lastRecord.msgId !== body.msgId) {
      return notFound();
    }
    if (lastRecord.userId !== claims.sub) {
      return HttpResponse.json({ message: "Forbidden" }, { status: 403 });
    }
    feedbackRecords = [...feedbackRecords, body];
    return new HttpResponse(null, { status: 204 });
  }),
];

import { useCallback, useEffect, useRef, useState } from "react";
import type {
  ChatTurn,
  ChunkPassage,
  DocumentGet,
  DocumentList,
  Feedback,
  QuestionAccepted,
  QuestionRequest,
  StreamEvent,
} from "../api/types";
import { ApiError, apiRequest } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import {
  answerStyle,
  type AnswerStyle,
  type ChatExchange,
  type Citation,
  type FeedbackRating,
} from "../chat/types";
import { cancelAnswerStream, openAnswerStream } from "../chat/stream";

const MAX_QUESTION_CHARS = 2000;
const MAX_CHAT_TURNS = 6;

const NEGATIVE_REASONS = [
  { value: "INCORRECT", label: "Incorrect" },
  { value: "INCOMPLETE", label: "Incomplete" },
  { value: "NOT_RELEVANT", label: "Not relevant" },
] as const;

type PanelState =
  | { status: "loading"; chunkId: string }
  | { status: "ready"; chunkId: string; passage: ChunkPassage }
  | { status: "error"; chunkId: string; error: string };

function describeError(cause: unknown): string {
  if (cause instanceof ApiError || cause instanceof Error) {
    return cause.message;
  }
  return "Unexpected error";
}

function buildChatContext(exchanges: ChatExchange[]): ChatTurn[] {
  const turns: ChatTurn[] = [];
  for (const exchange of exchanges) {
    if (exchange.streaming || exchange.answer.length === 0) {
      continue;
    }
    turns.push({ role: "user", text: exchange.question });
    turns.push({ role: "assistant", text: exchange.answer });
  }
  return turns.slice(-MAX_CHAT_TURNS);
}

function statusLabel(status: string): string {
  switch (status) {
    case "generating":
      return "Generating answer...";
    case "retrieving":
      return "Retrieving passages...";
    case "retrieval_only":
      return "Retrieval-only mode";
    case "budget_exhausted":
      return "Token budget exhausted";
    default:
      return status.replace(/_/g, " ");
  }
}

function formatPages(passage: ChunkPassage): string {
  return passage.pageEnd !== passage.pageStart
    ? `pp. ${passage.pageStart}-${passage.pageEnd}`
    : `p. ${passage.pageStart}`;
}

function styleClass(style: AnswerStyle): string {
  return style === "normal" ? "" : ` chat-message--${style}`;
}

export function ChatPage() {
  const { getAccessToken } = useAuth();
  const token = getAccessToken();

  const [draft, setDraft] = useState("");
  const [exchanges, setExchanges] = useState<ChatExchange[]>([]);
  const [activeMsgId, setActiveMsgId] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);

  const [indexedFiles, setIndexedFiles] = useState<DocumentGet[]>([]);
  const [selectedFileIds, setSelectedFileIds] = useState<string[]>([]);
  const [isLoadingFiles, setIsLoadingFiles] = useState(true);
  const [filesError, setFilesError] = useState<string | null>(null);

  const [panel, setPanel] = useState<PanelState | null>(null);
  const [feedbackReasonFor, setFeedbackReasonFor] = useState<string | null>(
    null,
  );
  const [feedbackError, setFeedbackError] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const activeMsgIdRef = useRef<string | null>(null);
  const streamUrlRef = useRef<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const seenEventsRef = useRef<Map<string, Set<string>>>(new Map());

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      controllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setIsLoadingFiles(true);
    setFilesError(null);
    apiRequest<DocumentList>("/documents?status=INDEXED", {
      token,
      signal: controller.signal,
    })
      .then((list) => {
        if (!controller.signal.aborted) {
          setIndexedFiles(
            list.items.filter((document) => document.status === "INDEXED"),
          );
        }
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (cause instanceof DOMException && cause.name === "AbortError") {
          return;
        }
        setFilesError(describeError(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoadingFiles(false);
        }
      });
    return () => controller.abort();
  }, [token]);

  const finish = useCallback((exchangeId: string, patch: Partial<ChatExchange>) => {
    setExchanges((current) =>
      current.map((exchange) =>
        exchange.id === exchangeId
          ? { ...exchange, streaming: false, ...patch }
          : exchange,
      ),
    );
    if (activeMsgIdRef.current === exchangeId) {
      activeMsgIdRef.current = null;
      setActiveMsgId(null);
    }
  }, []);

  const handleEvent = useCallback(
    (exchangeId: string, event: StreamEvent) => {
      // A reconnect replays from Last-Event-ID and can repeat the boundary
      // event. The edge also injects a synthetic seq-1 budget status next to the
      // worker's own seq-1 status, so a status keys on its code as well.
      const seen = seenEventsRef.current.get(exchangeId) ?? new Set<string>();
      const eventKey =
        event.type === "status"
          ? `${event.type}:${event.seq}:${event.status ?? ""}`
          : `${event.type}:${event.seq}`;
      if (seen.has(eventKey)) {
        return;
      }
      seen.add(eventKey);
      seenEventsRef.current.set(exchangeId, seen);

      if (event.type === "final") {
        finish(exchangeId, {
          outcome: event.outcome ?? null,
          usage: event.usage ?? null,
          status: null,
        });
        return;
      }
      if (event.type === "error") {
        finish(exchangeId, {
          error: { code: event.code ?? "ERROR", message: event.message ?? null },
        });
        return;
      }
      setExchanges((current) =>
        current.map((exchange) => {
          if (exchange.id !== exchangeId) {
            return exchange;
          }
          if (event.type === "token") {
            return { ...exchange, answer: exchange.answer + (event.text ?? "") };
          }
          if (event.type === "citation") {
            if (event.n == null || event.chunkId == null) {
              return exchange;
            }
            const duplicate = exchange.citations.some(
              (citation) =>
                citation.n === event.n && citation.chunkId === event.chunkId,
            );
            if (duplicate) {
              return exchange;
            }
            return {
              ...exchange,
              citations: [
                ...exchange.citations,
                { n: event.n, chunkId: event.chunkId },
              ],
            };
          }
          if (event.type === "status") {
            return {
              ...exchange,
              status: event.status ?? null,
              budgetExhausted:
                exchange.budgetExhausted || event.status === "budget_exhausted",
            };
          }
          return exchange;
        }),
      );
    },
    [finish],
  );

  const send = async () => {
    if (activeMsgIdRef.current !== null || isSending) {
      return;
    }
    const question = draft.trim();
    if (!question || question.length > MAX_QUESTION_CHARS) {
      return;
    }
    if (!token) {
      setPageError("You are not signed in.");
      return;
    }

    setIsSending(true);
    setPageError(null);
    setFeedbackError(null);

    const body: QuestionRequest = {
      question,
      chatContext: buildChatContext(exchanges),
    };
    if (selectedFileIds.length > 0) {
      body.fileIds = selectedFileIds;
    }

    try {
      const accepted = await apiRequest<QuestionAccepted>("/questions", {
        method: "POST",
        body,
        token,
      });
      if (!mountedRef.current) {
        return;
      }
      const exchange: ChatExchange = {
        id: accepted.msgId,
        msgId: accepted.msgId,
        question,
        answer: "",
        citations: [],
        streaming: true,
        status: null,
        outcome: null,
        usage: null,
        error: null,
        budgetExhausted: false,
        stopped: false,
        feedback: null,
      };
      setExchanges((current) => [...current, exchange]);
      setDraft("");
      activeMsgIdRef.current = accepted.msgId;
      streamUrlRef.current = accepted.streamUrl;
      setActiveMsgId(accepted.msgId);

      const controller = new AbortController();
      controllerRef.current = controller;
      openAnswerStream({
        streamUrl: accepted.streamUrl,
        token,
        signal: controller.signal,
        onEvent: (event) => handleEvent(accepted.msgId, event),
        onClose: () => finish(accepted.msgId, {}),
        onError: (error) => {
          controller.abort();
          finish(accepted.msgId, {
            error: { code: "STREAM_FAILED", message: error.message },
          });
        },
      });
    } catch (cause: unknown) {
      if (mountedRef.current) {
        setPageError(`Could not send the question: ${describeError(cause)}`);
      }
    } finally {
      if (mountedRef.current) {
        setIsSending(false);
      }
    }
  };

  const stop = async () => {
    const msgId = activeMsgIdRef.current;
    const streamUrl = streamUrlRef.current;
    if (!msgId || !streamUrl) {
      return;
    }
    controllerRef.current?.abort();
    controllerRef.current = null;
    activeMsgIdRef.current = null;
    streamUrlRef.current = null;
    setActiveMsgId(null);
    setExchanges((current) =>
      current.map((exchange) =>
        exchange.id === msgId
          ? {
              ...exchange,
              streaming: false,
              stopped: true,
              outcome: "cancelled",
              status: null,
            }
          : exchange,
      ),
    );
    try {
      await cancelAnswerStream(streamUrl, token ?? "");
    } catch (cause: unknown) {
      if (mountedRef.current) {
        setPageError(`Could not stop the answer: ${describeError(cause)}`);
      }
    }
  };

  const rate = async (
    exchange: ChatExchange,
    rating: FeedbackRating,
    reasonCode?: string,
  ) => {
    if (!exchange.msgId) {
      return;
    }
    setFeedbackError(null);
    const body: Feedback = { msgId: exchange.msgId, rating };
    if (rating === "down") {
      body.reasonCode = reasonCode ?? null;
    }
    try {
      await apiRequest<void>("/feedback", { method: "POST", body, token });
      if (!mountedRef.current) {
        return;
      }
      setExchanges((current) =>
        current.map((item) =>
          item.id === exchange.id ? { ...item, feedback: rating } : item,
        ),
      );
      setFeedbackReasonFor(null);
    } catch (cause: unknown) {
      if (mountedRef.current) {
        setFeedbackError(describeError(cause));
      }
    }
  };

  const openCitation = async (citation: Citation) => {
    setPanel({ status: "loading", chunkId: citation.chunkId });
    try {
      const passage = await apiRequest<ChunkPassage>(
        `/chunks/${encodeURIComponent(citation.chunkId)}`,
        { token },
      );
      if (mountedRef.current) {
        setPanel({ status: "ready", chunkId: citation.chunkId, passage });
      }
    } catch (cause: unknown) {
      if (mountedRef.current) {
        setPanel({
          status: "error",
          chunkId: citation.chunkId,
          error: describeError(cause),
        });
      }
    }
  };

  const toggleFile = (docId: string) => {
    setSelectedFileIds((current) =>
      current.includes(docId)
        ? current.filter((item) => item !== docId)
        : [...current, docId],
    );
  };

  const overLimit = draft.length > MAX_QUESTION_CHARS;
  const panelPages =
    panel?.status === "ready" ? formatPages(panel.passage) : null;
  const canSend =
    draft.trim().length > 0 &&
    !overLimit &&
    activeMsgId === null &&
    !isSending &&
    token !== null;

  return (
    <section className="panel chat-page" aria-labelledby="chat-title">
      <header className="page-header">
        <div>
          <h1 id="chat-title">Chat</h1>
          <p className="page-subtitle">
            Ask a question about the files you are entitled to see.
          </p>
        </div>
      </header>

      <div className="chat-body">
        <div className="chat-main">
          <ol className="chat-messages" aria-label="Conversation">
            {exchanges.length === 0 ? (
              <li className="chat-empty">
                <p>Ask your first question to get a cited answer.</p>
              </li>
            ) : null}
            {exchanges.map((exchange) => {
              const style = answerStyle(exchange);
              return (
                <li key={exchange.id} className="chat-exchange">
                  <article className="chat-message chat-message--user">
                    <p>{exchange.question}</p>
                  </article>
                  <article
                    className={`chat-message chat-message--assistant${styleClass(style)}`}
                    data-style={style}
                    aria-live="polite"
                  >
                    {exchange.answer ? (
                      <p className="chat-answer">{exchange.answer}</p>
                    ) : exchange.streaming ? (
                      <p className="chat-thinking" role="status">
                        {exchange.status
                          ? statusLabel(exchange.status)
                          : "Generating answer..."}
                      </p>
                    ) : null}

                    {exchange.citations.length > 0 ? (
                      <div className="citation-chips" aria-label="Citations">
                        {exchange.citations.map((citation) => (
                          <button
                            key={`${citation.n}-${citation.chunkId}`}
                            type="button"
                            className="citation-chip"
                            aria-label={`Citation ${citation.n}`}
                            onClick={() => void openCitation(citation)}
                          >
                            [{citation.n}]
                          </button>
                        ))}
                      </div>
                    ) : null}

                    {exchange.budgetExhausted ? (
                      <p className="chat-notice chat-notice--budget">
                        Token budget exhausted; the answer may be incomplete.
                      </p>
                    ) : null}
                    {style === "insufficient" ? (
                      <p className="chat-notice">
                        Not enough context in the available files to answer with
                        citations.
                      </p>
                    ) : null}
                    {style === "retrieval-only" ? (
                      <p className="chat-notice">
                        Retrieval-only answer: the token quota is exhausted, so
                        sources are shown without generated text.
                      </p>
                    ) : null}
                    {style === "denied" ? (
                      <p className="chat-notice">This question was declined.</p>
                    ) : null}
                    {style === "cancelled" ? (
                      <p className="chat-notice">Stopped.</p>
                    ) : null}
                    {exchange.error ? (
                      <p className="chat-notice chat-notice--error">
                        Error {exchange.error.code}
                        {exchange.error.message
                          ? `: ${exchange.error.message}`
                          : ""}
                      </p>
                    ) : null}

                    {!exchange.streaming && exchange.msgId ? (
                      exchange.feedback ? (
                        <p className="chat-feedback-note">
                          Thanks for your feedback.
                        </p>
                      ) : (
                        <div
                          className="chat-feedback"
                          aria-label="Rate this answer"
                        >
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => void rate(exchange, "up")}
                          >
                            Helpful
                          </button>
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => setFeedbackReasonFor(exchange.id)}
                          >
                            Not helpful
                          </button>
                          {feedbackReasonFor === exchange.id ? (
                            <select
                              aria-label="Reason for negative feedback"
                              defaultValue=""
                              onChange={(event) => {
                                if (event.target.value) {
                                  void rate(
                                    exchange,
                                    "down",
                                    event.target.value,
                                  );
                                }
                              }}
                            >
                              <option value="" disabled>
                                Choose a reason
                              </option>
                              {NEGATIVE_REASONS.map((reason) => (
                                <option key={reason.value} value={reason.value}>
                                  {reason.label}
                                </option>
                              ))}
                            </select>
                          ) : null}
                        </div>
                      )
                    ) : null}
                  </article>
                </li>
              );
            })}
          </ol>

          <fieldset className="fieldset chat-files">
            <legend>Files</legend>
            {isLoadingFiles ? (
              <p className="hint" role="status">
                Loading indexed files...
              </p>
            ) : null}
            {filesError ? (
              <p className="form-error" role="alert">
                Could not load files: {filesError}
              </p>
            ) : null}
            {!isLoadingFiles && !filesError && indexedFiles.length === 0 ? (
              <p className="hint">No indexed files yet.</p>
            ) : null}
            {indexedFiles.map((document) => (
              <label key={document.docId} className="checkbox-row">
                <input
                  type="checkbox"
                  checked={selectedFileIds.includes(document.docId)}
                  onChange={() => toggleFile(document.docId)}
                />
                <span>{document.filename}</span>
              </label>
            ))}
            {selectedFileIds.length > 0 ? (
              <>
                <p className="selection-note" role="status">
                  Answering from selected files only.
                </p>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => setSelectedFileIds([])}
                >
                  Clear selection
                </button>
              </>
            ) : (
              <p className="hint">
                No files selected: answers use every file you are entitled to
                see.
              </p>
            )}
          </fieldset>

          <form
            className="chat-composer"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <label htmlFor="chat-question">Question</label>
            <textarea
              id="chat-question"
              name="question"
              rows={3}
              maxLength={MAX_QUESTION_CHARS}
              value={draft}
              aria-describedby="chat-counter"
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.nativeEvent.isComposing) {
                  return;
                }
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void send();
                }
              }}
            />
            <div className="chat-composer-footer">
              <span
                id="chat-counter"
                className={
                  overLimit
                    ? "chat-counter chat-counter--over"
                    : "chat-counter"
                }
                aria-live="polite"
              >
                {draft.length} / {MAX_QUESTION_CHARS}
              </span>
              <div className="chat-actions">
                {activeMsgId ? (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => void stop()}
                  >
                    Stop
                  </button>
                ) : null}
                <button type="submit" className="primary" disabled={!canSend}>
                  Start
                </button>
              </div>
            </div>
          </form>

          {pageError ? (
            <p className="form-error" role="alert">
              {pageError}
            </p>
          ) : null}
          {feedbackError ? (
            <p className="form-error" role="alert">
              Could not record feedback: {feedbackError}
            </p>
          ) : null}
        </div>

        {panel ? (
          <aside className="citation-panel" aria-label="Citation passage">
            <header className="citation-panel-header">
              <h2>Citation</h2>
              <button
                type="button"
                className="link-button"
                onClick={() => setPanel(null)}
              >
                Close
              </button>
            </header>
            {panel.status === "loading" ? (
              <p role="status">Loading passage...</p>
            ) : null}
            {panel.status === "error" ? (
              <p className="form-error" role="alert">
                Could not load the passage: {panel.error}
              </p>
            ) : null}
            {panel.status === "ready" ? (
              <>
                {panel.passage.title ? (
                  <p className="citation-title">
                    {panel.passage.title}
                    {panelPages ? ` (${panelPages})` : ""}
                  </p>
                ) : null}
                <p className="citation-text">{panel.passage.text}</p>
              </>
            ) : null}
          </aside>
        ) : null}
      </div>
    </section>
  );
}

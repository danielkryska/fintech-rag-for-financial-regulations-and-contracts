import { fetchEventSource } from "@microsoft/fetch-event-source";
import { ApiError } from "../api/client";
import type { StreamEvent } from "../api/types";
import { EDGE_BASE_URL } from "../config";

const RETRY_BACKOFF_MS = [400, 800, 1600] as const;

interface TerminalStreamError extends Error {
  terminal: true;
}

function terminalError(message: string): TerminalStreamError {
  return Object.assign(new Error(message), { terminal: true as const });
}

function isTerminal(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    (error as { terminal?: unknown }).terminal === true
  );
}

export function resolveEdgeUrl(pathOrUrl: string): string {
  if (/^https?:\/\//i.test(pathOrUrl)) {
    return pathOrUrl;
  }
  const path = pathOrUrl.startsWith("/") ? pathOrUrl : `/${pathOrUrl}`;
  return `${EDGE_BASE_URL}${path}`;
}

interface OpenAnswerStreamOptions {
  streamUrl: string;
  token: string;
  signal: AbortSignal;
  onEvent: (event: StreamEvent) => void;
  onClose: () => void;
  onError: (error: Error) => void;
}

export function openAnswerStream({
  streamUrl,
  token,
  signal,
  onEvent,
  onClose,
  onError,
}: OpenAnswerStreamOptions): void {
  let retries = 0;
  let lastEventId: string | null = null;
  let terminalSeen = false;
  let terminalReported = false;
  let reconnectTimer: number | null = null;

  const clearReconnect = () => {
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };

  const reportTerminal = (error: Error) => {
    if (terminalReported) {
      return;
    }
    terminalReported = true;
    clearReconnect();
    onError(error);
  };

  const scheduleReconnect = () => {
    if (signal.aborted) {
      return;
    }
    if (retries >= RETRY_BACKOFF_MS.length) {
      reportTerminal(
        new Error("The answer stream ended before it completed."),
      );
      return;
    }
    const delay = RETRY_BACKOFF_MS[retries];
    retries += 1;
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, delay);
  };

  const connect = () => {
    if (signal.aborted) {
      return;
    }
    let closedCleanly = false;
    const headers: Record<string, string> = {
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    };
    if (lastEventId) {
      headers["last-event-id"] = lastEventId;
    }

    void fetchEventSource(resolveEdgeUrl(streamUrl), {
      method: "GET",
      headers,
      signal,
      // The default listener aborts the stream when the tab is hidden; the answer
      // keeps generating server-side, so keeping the connection open is correct.
      openWhenHidden: true,
      async onopen(response) {
        if (!response.ok) {
          throw terminalError(
            `The answer stream failed (${response.status}).`,
          );
        }
        const contentType = response.headers.get("content-type") ?? "";
        if (!contentType.startsWith("text/event-stream")) {
          throw terminalError(
            "The answer stream returned an unexpected response.",
          );
        }
      },
      onmessage(message) {
        retries = 0;
        if (message.id) {
          lastEventId = message.id;
        }
        if (!message.data) {
          return;
        }
        try {
          const event = JSON.parse(message.data) as StreamEvent;
          if (event.type === "final" || event.type === "error") {
            terminalSeen = true;
          }
          onEvent(event);
        } catch {
          // One malformed frame must not tear down the rest of the answer.
        }
      },
      onclose() {
        closedCleanly = !terminalSeen && !signal.aborted;
      },
      onerror(error) {
        // Throwing makes fetch-event-source dispose and reject; the promise
        // handlers below decide between a reconnect and a terminal error.
        throw error;
      },
    })
      .then(() => {
        if (closedCleanly) {
          scheduleReconnect();
        } else if (terminalSeen && !signal.aborted) {
          onClose();
        }
      })
      .catch((error: unknown) => {
        if (signal.aborted) {
          return;
        }
        if (terminalSeen) {
          onClose();
          return;
        }
        if (isTerminal(error)) {
          reportTerminal(
            error instanceof Error ? error : new Error(String(error)),
          );
          return;
        }
        scheduleReconnect();
      });
  };

  signal.addEventListener(
    "abort",
    () => {
      clearReconnect();
    },
    { once: true },
  );
  connect();
}

export async function cancelAnswerStream(
  streamUrl: string,
  token: string,
): Promise<void> {
  const response = await fetch(`${resolveEdgeUrl(streamUrl)}/cancel`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) {
    throw new ApiError(response.status, "The answer could not be stopped.");
  }
}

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

  void fetchEventSource(resolveEdgeUrl(streamUrl), {
    method: "GET",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    },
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
      if (!message.data) {
        return;
      }
      try {
        onEvent(JSON.parse(message.data) as StreamEvent);
      } catch {
        // One malformed frame must not tear down the rest of the answer.
      }
    },
    onclose() {
      onClose();
    },
    onerror(error) {
      if (isTerminal(error) || retries >= RETRY_BACKOFF_MS.length) {
        // Throwing makes fetch-event-source dispose and reject; the promise
        // catch below then reports one terminal error to the page.
        throw error;
      }
      const delay = RETRY_BACKOFF_MS[retries];
      retries += 1;
      // Returning a delay keeps the stream alive and lets fetch-event-source
      // reconnect with the last SSE id it saw in its Last-Event-ID header.
      return delay;
    },
  }).catch((error: unknown) => {
    onError(error instanceof Error ? error : new Error(String(error)));
  });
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

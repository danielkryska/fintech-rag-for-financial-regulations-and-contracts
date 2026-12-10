import { fetchEventSource } from "@microsoft/fetch-event-source";
import { ApiError } from "../api/client";
import type { StreamEvent } from "../api/types";
import { EDGE_BASE_URL } from "../config";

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
        throw new Error(`The answer stream failed (${response.status}).`);
      }
      const contentType = response.headers.get("content-type") ?? "";
      if (!contentType.startsWith("text/event-stream")) {
        throw new Error("The answer stream returned an unexpected response.");
      }
    },
    onmessage(message) {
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
      onError(error instanceof Error ? error : new Error(String(error)));
    },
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

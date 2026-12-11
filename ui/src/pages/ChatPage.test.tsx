import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";
import { API_BASE_URL, EDGE_BASE_URL } from "../config";
import type { DocumentGet } from "../api/types";
import { server } from "../mocks/server";
import {
  droppedSseResponse,
  getChatMockFeedback,
  lastChatMockRecord,
  sseResponse,
  streamEvent,
} from "../mocks/chat";
import { setMockDocuments } from "../mocks/state";
import { ALICE_CLAIMS, authFor, renderWithAuth } from "../test/auth";
import { ChatPage } from "./ChatPage";

const ANSWER_TEXT =
  "The supplier is not liable for indirect losses under clause 12.3 of the service agreement.";

function makeDocument(overrides: Partial<DocumentGet> = {}): DocumentGet {
  return {
    docId: "doc-alpha",
    version: 1,
    filename: "alpha.pdf",
    sizeBytes: 1024,
    sha256: "a".repeat(64),
    mime: "application/pdf",
    aclGroups: ["/acme/geneva"],
    docClass: "general",
    tenant: "acme",
    status: "INDEXED",
    archived: false,
    reasonCode: null,
    currentStep: null,
    attempts: 0,
    startedAt: null,
    updatedAt: "2026-12-01T09:00:00Z",
    uploaderId: "rita",
    ...overrides,
  };
}

function renderChat() {
  return renderWithAuth(<ChatPage />, {
    auth: authFor(ALICE_CLAIMS),
    route: "/chat",
  });
}

async function ask(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(screen.getByLabelText("Question"), `${text}{enter}`);
}

describe("ChatPage", () => {
  it("sends on Enter, streams tokens, and opens the cited passage", async () => {
    const user = userEvent.setup();
    renderChat();

    await ask(user, "When is the supplier not liable?");

    expect(await screen.findByText(ANSWER_TEXT)).toBeInTheDocument();

    const chip = await screen.findByRole("button", { name: "Citation 1" });
    await user.click(chip);

    const panel = await screen.findByRole("complementary", {
      name: "Citation passage",
    });
    expect(
      await screen.findByText(/consequential losses under clause 12.3/),
    ).toBeInTheDocument();
    expect(panel).toHaveTextContent("Service agreement");
  });

  it("adds a line on Shift+Enter without sending", async () => {
    const user = userEvent.setup();
    let questionCalls = 0;
    server.use(
      http.post(`${API_BASE_URL}/questions`, () => {
        questionCalls += 1;
        return HttpResponse.json(
          { msgId: "unexpected", streamUrl: "/stream/unexpected" },
          { status: 202 },
        );
      }),
    );
    renderChat();

    const box = screen.getByLabelText("Question") as HTMLTextAreaElement;
    await user.type(box, "Line one{shift>}{enter}{/shift}Line two");

    expect(questionCalls).toBe(0);
    expect(box.value).toBe("Line one\nLine two");
    expect(
      screen.getByText("Ask your first question to get a cited answer."),
    ).toBeInTheDocument();
  });

  it("counts characters and blocks a question over 2,000 characters", async () => {
    let questionCalls = 0;
    server.use(
      http.post(`${API_BASE_URL}/questions`, () => {
        questionCalls += 1;
        return HttpResponse.json(
          { msgId: "unexpected", streamUrl: "/stream/unexpected" },
          { status: 202 },
        );
      }),
    );
    renderChat();

    const box = screen.getByLabelText("Question");
    fireEvent.change(box, { target: { value: "a".repeat(2000) } });
    expect(screen.getByText("2000 / 2000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeEnabled();

    fireEvent.change(box, { target: { value: "a".repeat(2001) } });
    expect(screen.getByText("2001 / 2000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();

    fireEvent.keyDown(box, { key: "Enter" });
    expect(questionCalls).toBe(0);
  });

  it("Stop aborts the stream and calls the cancel endpoint", async () => {
    const user = userEvent.setup();
    let cancelCalls = 0;
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, () =>
        sseResponse(
          [
            streamEvent("stream-test", 1, {
              type: "status",
              status: "generating",
            }),
            streamEvent("stream-test", 2, {
              type: "token",
              text: "Partial answer",
            }),
          ],
          { open: true },
        ),
      ),
      http.post(`${EDGE_BASE_URL}/stream/:msgId/cancel`, () => {
        cancelCalls += 1;
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderChat();

    await ask(user, "Stop this answer");
    expect(await screen.findByText("Partial answer")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Stop" }));

    await waitFor(() => expect(cancelCalls).toBe(1));
    expect(await screen.findByText("Stopped.")).toBeInTheDocument();
  });

  it("reconnects with Last-Event-ID and drops replayed seqs", async () => {
    const user = userEvent.setup();
    let calls = 0;
    const lastEventIds: Array<string | null> = [];
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, ({ request }) => {
        calls += 1;
        lastEventIds.push(request.headers.get("last-event-id"));
        if (calls === 1) {
          return droppedSseResponse([
            streamEvent("stream-test", 1, {
              type: "status",
              status: "generating",
            }),
            streamEvent("stream-test", 2, {
              type: "token",
              text: "Hello ",
            }),
          ]);
        }
        return sseResponse([
          streamEvent("stream-test", 2, {
            type: "token",
            text: "Hello ",
          }),
          streamEvent("stream-test", 3, {
            type: "token",
            text: "world",
          }),
          streamEvent("stream-test", 4, {
            type: "final",
            outcome: "answered",
          }),
        ]);
      }),
    );
    renderChat();

    await ask(user, "Resume this answer");

    expect(
      await screen.findByText("Hello world", undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    await waitFor(() => expect(calls).toBe(2));
    expect(lastEventIds[1]).toBe("2-0");
    expect(screen.queryByText("Hello Hello world")).not.toBeInTheDocument();
    expect(screen.queryByText(/Error STREAM_FAILED/)).not.toBeInTheDocument();
  });

  it("reconnects when a clean stream ends without a final", async () => {
    const user = userEvent.setup();
    let calls = 0;
    const lastEventIds: Array<string | null> = [];
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, ({ request }) => {
        calls += 1;
        lastEventIds.push(request.headers.get("last-event-id"));
        if (calls === 1) {
          return sseResponse([
            streamEvent("stream-test", 1, {
              type: "status",
              status: "generating",
            }),
            streamEvent("stream-test", 2, {
              type: "token",
              text: "Hello ",
            }),
          ]);
        }
        return sseResponse([
          streamEvent("stream-test", 3, {
            type: "token",
            text: "again",
          }),
          streamEvent("stream-test", 4, {
            type: "final",
            outcome: "answered",
          }),
        ]);
      }),
    );
    renderChat();

    await ask(user, "Idle timeout question");

    expect(
      await screen.findByText("Hello again", undefined, { timeout: 5000 }),
    ).toBeInTheDocument();
    await waitFor(() => expect(calls).toBe(2));
    expect(lastEventIds[1]).toBe("2-0");
    expect(
      await screen.findByRole("button", { name: "Helpful" }),
    ).toBeInTheDocument();
  });

  it("keeps a synthetic seq-1 status alongside a seq-1 final", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, () =>
        sseResponse([
          streamEvent("stream-test", 1, {
            type: "status",
            status: "budget_exhausted",
          }),
          streamEvent("stream-test", 1, {
            type: "final",
            outcome: "insufficientContext",
          }),
        ]),
      ),
    );
    const { container } = renderChat();

    await ask(user, "Budget question");

    await waitFor(() => {
      expect(
        container.querySelector('[data-style="insufficient"]'),
      ).not.toBeNull();
    });
    expect(
      screen.getByText("Token budget exhausted; the answer may be incomplete."),
    ).toBeInTheDocument();
    expect(screen.getByText(/Not enough context/)).toBeInTheDocument();
  });

  it("keeps the worker's seq-1 status next to the synthetic budget status", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, () =>
        sseResponse(
          [
            streamEvent("stream-test", 1, {
              type: "status",
              status: "budget_exhausted",
            }),
            streamEvent("stream-test", 1, {
              type: "status",
              status: "generating",
            }),
            streamEvent("stream-test", 1, {
              type: "status",
              status: "budget_exhausted",
            }),
          ],
          { open: true },
        ),
      ),
    );
    renderChat();

    await ask(user, "Status collision question");

    expect(
      await screen.findByText("Generating answer..."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Token budget exhausted; the answer may be incomplete."),
    ).toBeInTheDocument();
    // The replayed budget status was dropped, so the live status line is not
    // the synthetic one.
    expect(screen.queryByText("Token budget exhausted")).not.toBeInTheDocument();
  });

  it("styles an insufficient-context answer distinctly", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, () =>
        sseResponse([
          streamEvent("stream-test", 1, {
            type: "status",
            status: "generating",
          }),
          streamEvent("stream-test", 2, {
            type: "final",
            outcome: "insufficientContext",
          }),
        ]),
      ),
    );
    const { container } = renderChat();

    await ask(user, "Geneva only question");

    await waitFor(() => {
      expect(
        container.querySelector('[data-style="insufficient"]'),
      ).not.toBeNull();
    });
    expect(screen.getByText(/Not enough context/)).toBeInTheDocument();
  });

  it("styles a retrieval-only answer and shows the budget notice", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(`${EDGE_BASE_URL}/stream/:msgId`, () =>
        sseResponse([
          streamEvent("stream-test", 1, {
            type: "status",
            status: "retrieval_only",
          }),
          streamEvent("stream-test", 2, {
            type: "status",
            status: "budget_exhausted",
          }),
          streamEvent("stream-test", 3, {
            type: "token",
            text: "Only sources are available.",
          }),
          streamEvent("stream-test", 4, {
            type: "final",
            outcome: "retrievalOnly",
          }),
        ]),
      ),
    );
    const { container } = renderChat();

    await ask(user, "Quota exhausted question");

    await waitFor(() => {
      expect(
        container.querySelector('[data-style="retrieval-only"]'),
      ).not.toBeNull();
    });
    expect(
      screen.getByText("Token budget exhausted; the answer may be incomplete."),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Retrieval-only answer: the token quota is exhausted/),
    ).toBeInTheDocument();
  });

  it("records a helpful rating", async () => {
    const user = userEvent.setup();
    const captured: unknown[] = [];
    server.use(
      http.post(`${API_BASE_URL}/feedback`, async ({ request }) => {
        captured.push(await request.json());
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderChat();

    await ask(user, "What does clause 12.3 say?");
    await user.click(await screen.findByRole("button", { name: "Helpful" }));

    await waitFor(() => expect(captured).toHaveLength(1));
    expect(captured[0]).toMatchObject({ rating: "up" });
    expect(captured[0]).not.toHaveProperty("reasonCode");
    expect(
      await screen.findByText("Thanks for your feedback."),
    ).toBeInTheDocument();
  });

  it("requires and sends a reason code for a negative rating", async () => {
    const user = userEvent.setup();
    renderChat();

    await ask(user, "What does clause 12.3 say?");
    await user.click(
      await screen.findByRole("button", { name: "Not helpful" }),
    );

    const select = await screen.findByLabelText(
      "Reason for negative feedback",
    );
    await user.selectOptions(select, "INCORRECT");

    await waitFor(() => expect(getChatMockFeedback()).toHaveLength(1));
    expect(getChatMockFeedback()[0]).toMatchObject({
      rating: "down",
      reasonCode: "INCORRECT",
    });
    expect(
      await screen.findByText("Thanks for your feedback."),
    ).toBeInTheDocument();
  });

  it("limits the answer to selected indexed files", async () => {
    const user = userEvent.setup();
    setMockDocuments([
      makeDocument({ docId: "doc-alpha", filename: "alpha.pdf" }),
      makeDocument({ docId: "doc-beta", filename: "beta.pdf" }),
    ]);
    renderChat();

    const alpha = await screen.findByLabelText("alpha.pdf");
    await user.click(alpha);
    expect(
      await screen.findByText("Answering from selected files only."),
    ).toBeInTheDocument();

    await ask(user, "Restricted question");
    await waitFor(() => {
      expect(lastChatMockRecord()?.fileIds).toEqual(["doc-alpha"]);
    });
    expect(lastChatMockRecord()?.question).toBe("Restricted question");
  });

  it("sends the prior turns as in-memory chat context", async () => {
    const user = userEvent.setup();
    renderChat();

    await ask(user, "First question");
    expect(await screen.findByText(ANSWER_TEXT)).toBeInTheDocument();
    await screen.findByRole("button", { name: "Helpful" });

    await ask(user, "Second question");
    await waitFor(() => {
      expect(lastChatMockRecord()?.question).toBe("Second question");
    });
    expect(lastChatMockRecord()?.chatContext).toEqual([
      { role: "user", text: "First question" },
      { role: "assistant", text: ANSWER_TEXT },
    ]);
  });
});

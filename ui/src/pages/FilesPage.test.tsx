import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { describe, expect, it, vi } from "vitest";
import { API_BASE_URL } from "../api/client";
import type { DocumentGet } from "../api/types";
import { server } from "../mocks/server";
import { getMockDocuments, setMockDocuments } from "../mocks/state";
import { ALICE_CLAIMS, authFor, renderWithAuth } from "../test/auth";
import { FilesPage } from "./FilesPage";

let documentSequence = 0;

function makeDocument(overrides: Partial<DocumentGet> = {}): DocumentGet {
  documentSequence += 1;
  return {
    docId: `test-doc-${documentSequence}`,
    version: 1,
    filename: `file-${documentSequence}.pdf`,
    sizeBytes: 1024,
    sha256: "a".repeat(64),
    mime: "application/pdf",
    aclGroups: ["/acme/geneva"],
    docClass: "general",
    tenant: "acme",
    status: "REGISTERED",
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

function rowCells(filename: string) {
  const cell = screen.getByText(filename).closest("tr");
  if (!cell) {
    throw new Error(`No row for ${filename}`);
  }
  return within(cell);
}

describe("FilesPage", () => {
  it("lists entitled files and hides other tenants' files", async () => {
    renderWithAuth(<FilesPage />);

    expect(await screen.findByText("policy-2026-01.pdf")).toBeInTheDocument();
    expect(screen.getByText("geneva-client-list.pdf")).toBeInTheDocument();
    expect(
      screen.queryByText("zurich-mandate.pdf"),
    ).not.toBeInTheDocument();
  });

  it("searches by file name and shows the empty state", async () => {
    const user = userEvent.setup();
    renderWithAuth(<FilesPage />);

    await screen.findByText("policy-2026-01.pdf");
    const search = screen.getByRole("searchbox", { name: "Search files" });

    await user.type(search, "policy");
    await waitFor(() => {
      expect(screen.getByText("policy-2026-01.pdf")).toBeInTheDocument();
      expect(
        screen.queryByText("geneva-client-list.pdf"),
      ).not.toBeInTheDocument();
    });

    await user.clear(search);
    await user.type(search, "no-such-file");
    expect(
      await screen.findByText("No files match your search."),
    ).toBeInTheDocument();
  });

  it("renames a file through the dialog", async () => {
    const user = userEvent.setup();
    renderWithAuth(<FilesPage />);

    await screen.findByText("policy-2026-01.pdf");
    await user.click(
      screen.getByRole("button", { name: "Rename policy-2026-01.pdf" }),
    );

    const input = screen.getByLabelText("New file name");
    await user.clear(input);
    await user.type(input, "policy-2026-02.pdf");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("policy-2026-02.pdf")).toBeInTheDocument();
    expect(screen.queryByText("policy-2026-01.pdf")).not.toBeInTheDocument();
  });

  it("archives a file through the confirmation dialog", async () => {
    const user = userEvent.setup();
    renderWithAuth(<FilesPage />);

    await screen.findByText("policy-2026-01.pdf");
    await user.click(
      screen.getByRole("button", { name: "Archive policy-2026-01.pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Archive" }));

    await waitFor(() => {
      expect(screen.queryByText("policy-2026-01.pdf")).not.toBeInTheDocument();
    });
  });

  it("does not offer rename or archive to non-admins", async () => {
    renderWithAuth(<FilesPage />, {
      auth: authFor(ALICE_CLAIMS),
    });

    await screen.findByText("policy-2026-01.pdf");
    expect(
      screen.queryByRole("button", { name: /rename/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /archive/i }),
    ).not.toBeInTheDocument();
  });

  it("shows an error state with a retry action", async () => {
    server.use(
      http.get(`${API_BASE_URL}/documents`, () =>
        HttpResponse.json({ message: "backend unavailable" }, { status: 500 }),
      ),
    );

    renderWithAuth(<FilesPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load files");
    expect(alert).toHaveTextContent("backend unavailable");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows the status meaning, current step, and quarantine reason", async () => {
    setMockDocuments([
      makeDocument({
        docId: "quarantined-doc",
        filename: "encrypted.pdf",
        status: "QUARANTINED",
        currentStep: "EXTRACT",
        reasonCode: "PDF_ENCRYPTED",
        updatedAt: "2026-12-01T12:00:00Z",
      }),
    ]);

    renderWithAuth(<FilesPage />);

    await screen.findByText("encrypted.pdf");
    const cells = rowCells("encrypted.pdf");
    expect(cells.getByText("QUARANTINED")).toBeInTheDocument();
    expect(cells.getByText("Needs attention")).toBeInTheDocument();
    expect(cells.getByText("Extracting text")).toBeInTheDocument();
    expect(cells.getByText("The PDF is encrypted.")).toBeInTheDocument();
    expect(
      cells.getByRole("button", { name: "Retry encrypted.pdf" }),
    ).toBeInTheDocument();
  });

  it("shows PROCESSED as ready and INDEXING/INDEXED as searchable", async () => {
    setMockDocuments([
      makeDocument({
        docId: "processed-doc",
        filename: "processed.pdf",
        status: "PROCESSED",
      }),
      makeDocument({
        docId: "indexing-doc",
        filename: "indexing.pdf",
        status: "INDEXING",
      }),
      makeDocument({
        docId: "indexed-doc",
        filename: "indexed.pdf",
        status: "INDEXED",
      }),
    ]);

    renderWithAuth(<FilesPage />);

    await screen.findByText("processed.pdf");
    expect(rowCells("processed.pdf").getByText("Ready")).toBeInTheDocument();
    expect(
      rowCells("indexing.pdf").getByText("Searchable"),
    ).toBeInTheDocument();
    expect(rowCells("indexed.pdf").getByText("Searchable")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Retry / }),
    ).not.toBeInTheDocument();
  });

  it("sorts files by updatedAt newest first with a stable docId tie-break", async () => {
    const items = [
      makeDocument({
        docId: "doc-b",
        filename: "tie-b.pdf",
        updatedAt: "2026-12-01T09:00:00Z",
      }),
      makeDocument({
        docId: "doc-a",
        filename: "tie-a.pdf",
        updatedAt: "2026-12-01T09:00:00Z",
      }),
      makeDocument({
        docId: "doc-z",
        filename: "oldest.pdf",
        updatedAt: "2026-12-01T08:00:00Z",
      }),
      makeDocument({
        docId: "doc-m",
        filename: "newest.pdf",
        updatedAt: "2026-12-01T10:00:00Z",
      }),
    ];
    server.use(
      http.get(`${API_BASE_URL}/documents`, () =>
        HttpResponse.json({ items, total: items.length }),
      ),
    );

    renderWithAuth(<FilesPage />);

    await screen.findByText("newest.pdf");
    const rows = screen.getAllByRole("row").slice(1);
    const names = rows.map(
      (row) => within(row).getAllByRole("cell")[0].textContent,
    );
    expect(names).toEqual([
      "newest.pdf",
      "tie-a.pdf",
      "tie-b.pdf",
      "oldest.pdf",
    ]);
  });

  it("offers Retry only for quarantined files and re-runs them", async () => {
    const user = userEvent.setup();
    setMockDocuments([
      makeDocument({
        docId: "quarantined-doc",
        filename: "quarantined.pdf",
        status: "QUARANTINED",
        currentStep: "EXTRACT",
        reasonCode: "PDF_ENCRYPTED",
        updatedAt: "2026-12-01T10:00:00Z",
      }),
      makeDocument({
        docId: "processed-doc",
        filename: "processed.pdf",
        status: "PROCESSED",
        updatedAt: "2026-12-01T11:00:00Z",
      }),
    ]);

    renderWithAuth(<FilesPage />);

    await screen.findByText("quarantined.pdf");
    expect(
      screen.queryByRole("button", { name: "Retry processed.pdf" }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Retry quarantined.pdf" }),
    );

    await waitFor(() => {
      expect(
        getMockDocuments().find((doc) => doc.docId === "quarantined-doc"),
      ).toMatchObject({ status: "EXTRACTING", attempts: 1, reasonCode: null });
    });
    await waitFor(() => {
      const cells = rowCells("quarantined.pdf");
      expect(cells.getByText("EXTRACTING")).toBeInTheDocument();
      expect(
        cells.queryByRole("button", { name: "Retry quarantined.pdf" }),
      ).not.toBeInTheDocument();
    });
  });

  it("polls while a file is non-final and stops once every file is final", async () => {
    const pollId = 987654;
    const realSetInterval = window.setInterval.bind(window);
    const pollHandlers: Array<() => void> = [];
    vi.spyOn(window, "setInterval").mockImplementation(
      ((handler: TimerHandler, timeout?: number, ...args: never[]) => {
        if (timeout === 10_000) {
          pollHandlers.push(handler as unknown as () => void);
          return pollId;
        }
        return realSetInterval(handler, timeout, ...args);
      }) as unknown as typeof window.setInterval,
    );
    const clearIntervalSpy = vi.spyOn(window, "clearInterval");

    let calls = 0;
    server.use(
      http.get(`${API_BASE_URL}/documents`, () => {
        calls += 1;
        const status = calls === 1 ? "EXTRACTING" : "PROCESSED";
        return HttpResponse.json({
          items: [
            makeDocument({
              docId: "poll-doc",
              filename: "polling.pdf",
              status,
              currentStep: calls === 1 ? "EXTRACT" : null,
            }),
          ],
          total: 1,
        });
      }),
    );

    renderWithAuth(<FilesPage />);

    await screen.findByText("polling.pdf");
    await waitFor(() => expect(pollHandlers.length).toBeGreaterThan(0));

    await act(async () => {
      pollHandlers[0]();
    });

    await waitFor(() => expect(calls).toBe(2));
    await waitFor(() =>
      expect(
        clearIntervalSpy.mock.calls.some(([id]) => id === pollId),
      ).toBe(true),
    );
    expect(rowCells("polling.pdf").getByText("PROCESSED")).toBeInTheDocument();
    expect(rowCells("polling.pdf").getByText("Ready")).toBeInTheDocument();
  });
});

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";
import { API_BASE_URL } from "../api/client";
import { server } from "../mocks/server";
import { ALICE_CLAIMS, authFor, renderWithAuth } from "../test/auth";
import { FilesPage } from "./FilesPage";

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
});

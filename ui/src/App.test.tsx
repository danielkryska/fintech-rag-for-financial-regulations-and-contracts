import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AppRoutes } from "./App";
import { ALICE_CLAIMS, authFor, renderWithAuth, RITA_CLAIMS } from "./test/auth";

describe("navigation and role gates", () => {
  it("shows Upload files disabled with a tooltip for non-admins", async () => {
    renderWithAuth(<AppRoutes />, {
      auth: authFor(ALICE_CLAIMS),
      route: "/files",
    });

    await screen.findByText("policy-2026-01.pdf");
    const disabled = screen.getByTestId("upload-nav-disabled");
    expect(disabled).toHaveAttribute(
      "title",
      "Upload requires the records-admin role",
    );
    expect(disabled).toHaveAttribute("aria-disabled", "true");
    expect(
      screen.queryByRole("link", { name: "Upload files" }),
    ).not.toBeInTheDocument();
  });

  it("blocks the upload page for non-admins", async () => {
    renderWithAuth(<AppRoutes />, {
      auth: authFor(ALICE_CLAIMS),
      route: "/upload",
    });

    expect(
      await screen.findByRole("heading", { name: "Access denied" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("PDF file")).not.toBeInTheDocument();
  });

  it("lets records-admin open the upload page", async () => {
    renderWithAuth(<AppRoutes />, {
      auth: authFor(RITA_CLAIMS),
      route: "/upload",
    });

    expect(
      await screen.findByRole("heading", { name: "Upload files" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("PDF file")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Upload files" }),
    ).toBeInTheDocument();
  });

  it("redirects the root route to the chat page", async () => {
    renderWithAuth(<AppRoutes />, {
      auth: authFor(RITA_CLAIMS),
      route: "/",
    });

    expect(
      await screen.findByRole("heading", { name: "Chat" }),
    ).toBeInTheDocument();
  });
});

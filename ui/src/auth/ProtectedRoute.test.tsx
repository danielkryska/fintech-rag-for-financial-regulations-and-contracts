import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import type { AuthState } from "./AuthContext";
import { AuthContext } from "./AuthContext";

function renderAtFiles(auth: AuthState) {
  return render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter initialEntries={["/files"]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthContext.Provider>,
  );
}

describe("login guard", () => {
  it("shows the sign-in page instead of files when signed out", () => {
    renderAtFiles({
      user: null,
      isLoading: false,
      error: null,
      signIn: vi.fn(),
      signOut: vi.fn(),
      getAccessToken: () => null,
    });

    expect(
      screen.getByRole("heading", { name: "RAG Files" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("starts sign-in when the button is clicked", async () => {
    const user = userEvent.setup();
    const signIn = vi.fn();
    renderAtFiles({
      user: null,
      isLoading: false,
      error: null,
      signIn,
      signOut: vi.fn(),
      getAccessToken: () => null,
    });

    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(signIn).toHaveBeenCalledTimes(1);
  });

  it("shows a checking state while the user store is read", () => {
    renderAtFiles({
      user: null,
      isLoading: true,
      error: null,
      signIn: vi.fn(),
      signOut: vi.fn(),
      getAccessToken: () => null,
    });

    expect(screen.getByRole("status")).toHaveTextContent("Checking sign-in");
  });
});

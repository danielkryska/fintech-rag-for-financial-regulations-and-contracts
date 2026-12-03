import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { AuthContext, type AuthState } from "../auth/AuthContext";
import { toAppUser } from "../auth/claims";
import { makeJwt } from "./jwt";

export const RITA_CLAIMS: Record<string, unknown> = {
  sub: "rita",
  tenant: "acme",
  name: "Rita",
  groups: ["/acme/geneva"],
  roles: ["records-admin", "user"],
};

export const ALICE_CLAIMS: Record<string, unknown> = {
  sub: "alice",
  tenant: "acme",
  name: "Alice",
  groups: ["/acme/geneva"],
  roles: ["user"],
};

export const BOB_CLAIMS: Record<string, unknown> = {
  sub: "bob",
  tenant: "acme",
  name: "Bob",
  groups: ["/acme/zurich"],
  roles: ["user"],
};

export function authFor(
  claims: Record<string, unknown>,
  overrides: Partial<AuthState> = {},
): AuthState {
  const token = makeJwt(claims);
  return {
    user: toAppUser(claims),
    isLoading: false,
    error: null,
    signIn: vi.fn(),
    signOut: vi.fn(),
    getAccessToken: () => token,
    ...overrides,
  };
}

export function signedOutAuth(): AuthState {
  return {
    user: null,
    isLoading: false,
    error: null,
    signIn: vi.fn(),
    signOut: vi.fn(),
    getAccessToken: () => null,
  };
}

interface RenderWithAuthOptions {
  auth?: AuthState;
  route?: string;
}

export function renderWithAuth(
  ui: ReactElement,
  { auth = authFor(RITA_CLAIMS), route = "/files" }: RenderWithAuthOptions = {},
) {
  return render(
    <AuthContext.Provider value={auth}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </AuthContext.Provider>,
  );
}

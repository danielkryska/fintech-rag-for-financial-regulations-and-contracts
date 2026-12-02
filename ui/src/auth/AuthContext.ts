import { createContext, useContext } from "react";
import type { AppUser } from "./claims";

export interface AuthState {
  user: AppUser | null;
  isLoading: boolean;
  error: string | null;
  signIn: () => void;
  signOut: () => void;
  getAccessToken: () => string | null;
}

export const AuthContext = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error("useAuth must be used inside an AuthContext provider");
  }
  return value;
}

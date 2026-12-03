import type { ReactNode } from "react";
import { useAuth } from "./AuthContext";
import { LoginPage } from "../components/LoginPage";

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { user, isLoading } = useAuth();

  if (isLoading) {
    return (
      <main className="centered-page" aria-live="polite">
        <p role="status">Checking sign-in...</p>
      </main>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  return <>{children}</>;
}

import type { ReactNode } from "react";
import { isRecordsAdmin } from "./claims";
import { useAuth } from "./AuthContext";

export function AdminRoute({ children }: { children: ReactNode }) {
  const { user } = useAuth();

  if (!isRecordsAdmin(user)) {
    return (
      <section className="panel" role="alert">
        <h1>Access denied</h1>
        <p>Uploading files requires the records-admin role.</p>
      </section>
    );
  }

  return <>{children}</>;
}

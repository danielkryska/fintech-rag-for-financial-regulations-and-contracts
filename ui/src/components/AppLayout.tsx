import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { isRecordsAdmin } from "../auth/claims";

export function AppLayout() {
  const { user, signOut } = useAuth();
  const admin = isRecordsAdmin(user);

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary">
        <div className="brand">RAG</div>
        <nav className="nav">
          <NavLink
            to="/chat"
            className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
          >
            New chat
          </NavLink>
          <NavLink
            to="/files"
            className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
          >
            Files
          </NavLink>
          {admin ? (
            <NavLink
              to="/upload"
              className={({ isActive }) =>
                isActive ? "nav-link active" : "nav-link"
              }
            >
              Upload files
            </NavLink>
          ) : (
            <span
              className="nav-link nav-link--disabled"
              title="Upload requires the records-admin role"
              aria-disabled="true"
              data-testid="upload-nav-disabled"
            >
              Upload files
            </span>
          )}
        </nav>
        <div className="sidebar-footer">
          {user ? (
            <>
              <div className="identity">
                <span className="identity-name">{user.name}</span>
                <span className="identity-tenant">{user.tenant}</span>
              </div>
              <button type="button" className="link-button" onClick={signOut}>
                Sign out
              </button>
            </>
          ) : null}
        </div>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}

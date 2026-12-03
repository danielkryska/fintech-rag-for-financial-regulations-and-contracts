import { useAuth } from "../auth/AuthContext";

export function LoginPage() {
  const { signIn, error } = useAuth();

  return (
    <main className="centered-page">
      <section className="login-card" aria-labelledby="login-title">
        <h1 id="login-title">RAG Files</h1>
        <p>
          Sign in with your organisation account to browse the files you are
          entitled to.
        </p>
        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="button" className="primary" onClick={signIn}>
          Sign in
        </button>
      </section>
    </main>
  );
}

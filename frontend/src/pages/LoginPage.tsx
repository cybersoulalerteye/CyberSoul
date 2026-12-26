import { useState, type FormEvent } from "react";
import { Button, Field, Input } from "../components/ui";
import { useAuth } from "../auth/AuthContext";
import { GoogleSignInButton } from "../components/auth/GoogleSignInButton";
import { Link } from "react-router-dom";

export function LoginPage() {
  const { login, loginWithGoogle, error } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [providerError, setProviderError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    try {
      await login(email.trim(), password);
    } catch {
      // The provider exposes the API error for this form.
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={submit}>
        <h1>Sign in to AlertEye</h1>
        <p>Use your organisation account to continue.</p>
        <Field label="Email" id="login-email">
          <Input id="login-email" type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} />
        </Field>
        <Field label="Password" id="login-password">
          <Input id="login-password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
        </Field>
        {error && <p role="alert">{error}</p>}
        {error?.startsWith("Verify your email address") && (
          <p className="auth-switch"><Link to={`/verify-email?email=${encodeURIComponent(email.trim())}`}>Verify this email</Link></p>
        )}
        <Button type="submit" variant="primary" disabled={submitting}>
          {submitting ? "Signing in…" : "Sign in"}
        </Button>
        <div className="auth-divider"><span>or</span></div>
        <GoogleSignInButton mode="signin" onCredential={loginWithGoogle} onError={setProviderError} />
        {providerError && <p className="auth-error" role="alert">{providerError}</p>}
        <p className="auth-switch">New to AlertEye? <Link to="/signup">Create an account</Link></p>
      </form>
    </main>
  );
}

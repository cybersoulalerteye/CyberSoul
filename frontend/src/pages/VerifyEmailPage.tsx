import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { Button, Field, Input } from "../components/ui";

export function VerifyEmailPage() {
  const [searchParams] = useSearchParams();
  const { verifyEmail, resendVerification, error: authError } = useAuth();
  const [email, setEmail] = useState(searchParams.get("email") ?? "");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const verify = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    setError(null);
    setSubmitting(true);
    try {
      await verifyEmail(email.trim(), code);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not verify this email.");
    } finally {
      setSubmitting(false);
    }
  };

  const resend = async () => {
    setError(null);
    setMessage(null);
    try {
      await resendVerification(email.trim());
      setMessage("If this account needs verification, a new code will be sent when the resend cooldown allows.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not request another code.");
    }
  };

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={verify}>
        <h1>Verify your email</h1>
        <p>Enter the six-digit code sent to your email. It expires after 10 minutes.</p>
        <Field label="Email" id="verify-email-address">
          <Input id="verify-email-address" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} />
        </Field>
        <Field label="Verification code" id="verify-email-code">
          <Input id="verify-email-code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))} />
        </Field>
        {(error || authError) && <p className="auth-error" role="alert">{error || authError}</p>}
        {message && <p className="auth-provider-note" role="status">{message}</p>}
        <Button type="submit" variant="primary" disabled={submitting || code.length !== 6}>
          {submitting ? "Verifying…" : "Verify email"}
        </Button>
        <Button type="button" variant="secondary" onClick={() => void resend()} disabled={!email.trim()}>
          Send another code
        </Button>
        <p className="auth-switch"><Link to="/login">Back to sign in</Link></p>
      </form>
    </main>
  );
}

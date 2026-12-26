import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { ApiError } from "../api/client";
import { GoogleSignInButton } from "../components/auth/GoogleSignInButton";
import { Button, Field, Input } from "../components/ui";

function generateStrongPassword(): string {
  const groups = [
    "ABCDEFGHJKLMNPQRSTUVWXYZ",
    "abcdefghijkmnopqrstuvwxyz",
    "23456789",
    "!@#$%&*-_+=?",
  ];
  const all = groups.join("");
  const randomIndex = (max: number) => {
    const values = new Uint32Array(1);
    crypto.getRandomValues(values);
    return values[0] % max;
  };
  const characters = groups.map((group) => group[randomIndex(group.length)]);
  while (characters.length < 18) characters.push(all[randomIndex(all.length)]);
  for (let index = characters.length - 1; index > 0; index -= 1) {
    const swap = randomIndex(index + 1);
    [characters[index], characters[swap]] = [characters[swap], characters[index]];
  }
  return characters.join("");
}

export function RegisterPage() {
  const { register, loginWithGoogle, error } = useAuth();
  const navigate = useNavigate();
  const [organisationName, setOrganisationName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);

  const submit = async (event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault();
    if (!formRef.current?.reportValidity()) return;
    if (submitting) return;
    if (password !== confirmation) {
      setFormError("Passwords do not match.");
      return;
    }
    setFormError(null);
    setSubmitting(true);
    try {
      await register(organisationName.trim(), email.trim(), password);
      navigate(`/verify-email?email=${encodeURIComponent(email.trim())}`);
    } catch (reason) {
      // A delivery failure leaves the account pending so the code can be resent.
      // The provider exposes the API message on this form.
      if (reason instanceof ApiError && reason.code === "verification_delivery_failed") {
        navigate(`/verify-email?email=${encodeURIComponent(email.trim())}`);
      }
    } finally {
      setSubmitting(false);
    }
  };

  const googleSignup = async (credential: string, name?: string) => {
    if (!name) {
      setFormError("Enter your organisation name before continuing with Google.");
      return;
    }
    setFormError(null);
    await loginWithGoogle(credential, name);
  };

  const suggestPassword = () => {
    const suggested = generateStrongPassword();
    setPassword(suggested);
    setConfirmation(suggested);
    setShowPassword(true);
    setFormError(null);
  };

  return (
    <main className="login-page">
      <form ref={formRef} className="login-card" onSubmit={(event) => void submit(event)}>
        <h1>Create your AlertEye account</h1>
        <p>Your organisation and administrator account will be saved securely.</p>
        <Field label="Organisation name" id="signup-organisation">
          <Input id="signup-organisation" autoComplete="organization" required minLength={2} maxLength={200} value={organisationName} onChange={(event) => setOrganisationName(event.target.value)} />
        </Field>
        <Field label="Email" id="signup-email">
          <Input id="signup-email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} />
        </Field>
        <Field label="Password" id="signup-password" hint="12+ characters with uppercase, lowercase, a number, and a symbol; no spaces.">
          <div className="password-field-controls">
            <Input id="signup-password" type={showPassword ? "text" : "password"} autoComplete="new-password" required minLength={12} value={password} onChange={(event) => { setPassword(event.target.value); setFormError(null); }} />
            <Button type="button" variant="secondary" size="sm" onClick={suggestPassword}>Suggest</Button>
          </div>
          <button className="auth-text-button" type="button" onClick={() => setShowPassword((shown) => !shown)}>
            {showPassword ? "Hide password" : "Show password"}
          </button>
        </Field>
        <Field label="Confirm password" id="signup-confirm-password">
          <Input id="signup-confirm-password" type={showPassword ? "text" : "password"} autoComplete="new-password" required value={confirmation} onChange={(event) => { setConfirmation(event.target.value); setFormError(null); }} />
        </Field>
        {(formError || error) && <p className="auth-error" role="alert">{formError || error}</p>}
        {error?.includes("already exists") && (
          <p className="auth-switch"><Link to={`/verify-email?email=${encodeURIComponent(email.trim())}`}>Verify this email or request a new code</Link></p>
        )}
        <Button type="button" variant="primary" disabled={submitting} onClick={() => void submit()}>
          {submitting ? "Creating account…" : "Create account"}
        </Button>
        <div className="auth-divider"><span>or</span></div>
        <GoogleSignInButton mode="signup" organisationName={organisationName.trim() || undefined} onCredential={googleSignup} onError={setFormError} />
        <p className="auth-switch">Already have an account? <Link to="/login">Sign in</Link></p>
      </form>
    </main>
  );
}

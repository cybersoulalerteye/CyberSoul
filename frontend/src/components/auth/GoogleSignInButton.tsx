import { useEffect, useRef } from "react";

type GoogleCredentialResponse = { credential?: string };

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (options: {
            client_id: string;
            callback: (response: GoogleCredentialResponse) => void;
            context: "signin" | "signup";
            ux_mode: "popup";
          }) => void;
          renderButton: (
            element: HTMLElement,
            options: {
              theme: "outline";
              size: "large";
              shape: "rectangular";
              text: "signin_with" | "signup_with";
              width: number;
            },
          ) => void;
        };
      };
    };
  }
}

type GoogleSignInButtonProps = {
  mode: "signin" | "signup";
  organisationName?: string;
  onCredential: (credential: string, organisationName?: string) => Promise<void>;
  onError: (message: string) => void;
};

export function GoogleSignInButton({
  mode,
  organisationName,
  onCredential,
  onError,
}: GoogleSignInButtonProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const credentialHandler = useRef(onCredential);
  const errorHandler = useRef(onError);
  const organisationRef = useRef(organisationName);
  const clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim();

  useEffect(() => {
    credentialHandler.current = onCredential;
    errorHandler.current = onError;
    organisationRef.current = organisationName;
  }, [onCredential, onError, organisationName]);

  useEffect(() => {
    if (!clientId || !mountRef.current) return;
    let cancelled = false;

    const renderGoogleButton = () => {
      const google = window.google;
      const mount = mountRef.current;
      if (cancelled || !google || !mount) return;
      google.accounts.id.initialize({
        client_id: clientId,
        context: mode,
        ux_mode: "popup",
        callback: (response) => {
          if (!response.credential) {
            errorHandler.current("Google did not return a sign-in credential.");
            return;
          }
          void credentialHandler.current(
            response.credential,
            organisationRef.current,
          ).catch((reason: unknown) => {
            errorHandler.current(
              reason instanceof Error ? reason.message : "Google sign-in failed.",
            );
          });
        },
      });
      mount.replaceChildren();
      google.accounts.id.renderButton(mount, {
        theme: "outline",
        size: "large",
        shape: "rectangular",
        text: mode === "signup" ? "signup_with" : "signin_with",
        width: Math.min(380, Math.max(240, mount.clientWidth)),
      });
    };

    if (window.google) {
      renderGoogleButton();
      return () => {
        cancelled = true;
      };
    }

    let script = document.getElementById(
      "google-identity-services",
    ) as HTMLScriptElement | null;
    if (!script) {
      script = document.createElement("script");
      script.id = "google-identity-services";
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.defer = true;
      document.head.append(script);
    }
    script.addEventListener("load", renderGoogleButton);
    script.addEventListener("error", () => {
      if (!cancelled) errorHandler.current("Google sign-in could not be loaded.");
    }, { once: true });
    return () => {
      cancelled = true;
      script?.removeEventListener("load", renderGoogleButton);
    };
  }, [clientId, mode]);

  if (!clientId) {
    return (
      <p className="auth-provider-note">
        Google sign-in is not configured. Set <code>VITE_GOOGLE_CLIENT_ID</code> and
        <code> GOOGLE_CLIENT_ID</code> to enable it.
      </p>
    );
  }
  return <div className="google-signin-button" ref={mountRef} aria-label="Continue with Google" />;
}

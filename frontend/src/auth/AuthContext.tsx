import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, apiRequest, jsonBody } from "../api/client";

export type AuthUser = {
  id: string;
  email: string;
  role: "admin" | "manager" | "operator" | "viewer";
  active: boolean;
  sites: { id: string; name: string }[];
};

type AuthContextValue = {
  user: AuthUser | null;
  loading: boolean;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  register: (organisationName: string, email: string, password: string) => Promise<void>;
  verifyEmail: (email: string, code: string) => Promise<void>;
  resendVerification: (email: string) => Promise<void>;
  loginWithGoogle: (credential: string, organisationName?: string) => Promise<void>;
  logout: () => Promise<void>;
  reload: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const payload = await apiRequest<AuthUser>("/api/auth/me");
      setUser(payload);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        setUser(null);
      } else {
        setError(reason instanceof Error ? reason.message : "Could not verify the current session.");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const login = useCallback(async (email: string, password: string) => {
    setError(null);
    try {
      await apiRequest("/api/auth/login", {
        method: "POST",
        body: jsonBody({ email, password }),
      });
      await reload();
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Sign-in failed.";
      setError(message);
      throw reason;
    }
  }, [reload]);

  const logout = useCallback(async () => {
    await apiRequest("/api/auth/logout", { method: "POST" });
    setUser(null);
  }, []);

  const register = useCallback(async (organisationName: string, email: string, password: string) => {
    setError(null);
    try {
      await apiRequest("/api/auth/register", {
        method: "POST",
        body: jsonBody({ organisation_name: organisationName, email, password }),
      });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Account creation failed.";
      setError(message);
      throw reason;
    }
  }, []);

  const verifyEmail = useCallback(async (email: string, code: string) => {
    setError(null);
    try {
      await apiRequest("/api/auth/verify-email", {
        method: "POST",
        body: jsonBody({ email, code }),
      });
      await reload();
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Email verification failed.";
      setError(message);
      throw reason;
    }
  }, [reload]);

  const resendVerification = useCallback(async (email: string) => {
    setError(null);
    await apiRequest("/api/auth/verification/resend", {
      method: "POST",
      body: jsonBody({ email }),
    });
  }, []);

  const loginWithGoogle = useCallback(async (credential: string, organisationName?: string) => {
    setError(null);
    try {
      await apiRequest("/api/auth/google", {
        method: "POST",
        body: jsonBody({ credential, organisation_name: organisationName }),
      });
      await reload();
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Google sign-in failed.";
      setError(message);
      throw reason;
    }
  }, [reload]);

  const value = useMemo(
    () => ({ user, loading, error, login, register, verifyEmail, resendVerification, loginWithGoogle, logout, reload }),
    [user, loading, error, login, register, verifyEmail, resendVerification, loginWithGoogle, logout, reload],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider.");
  return value;
}

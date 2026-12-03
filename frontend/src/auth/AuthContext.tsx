import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import * as api from "../api";
import { notify } from "../lib/notify";

const TOKEN_STORAGE_KEY = "marketing_agent_token";

interface AuthContextValue {
  token: string | null;
  user: api.User | null;
  loading: boolean;
  /** Set when /auth/me failed for a reason other than 401 (server slow or unreachable). */
  authError: string | null;
  /** Try /auth/me again after an authError. */
  retryAuth: () => void;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_STORAGE_KEY));
  const [user, setUser] = useState<api.User | null>(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    api
      .getCurrentUser(token)
      .then((currentUser) => {
        if (cancelled) return;
        setUser(currentUser);
        setAuthError(null);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof api.ApiError && err.status === 401) {
          // Token expired or invalid - clear it and fall back to the login page.
          localStorage.removeItem(TOKEN_STORAGE_KEY);
          setToken(null);
          setUser(null);
          return;
        }
        // Anything else (slow or unreachable backend, a request cut off by
        // navigation, a server error) keeps the user signed in; the route
        // guard shows the message with a Retry.
        setAuthError(api.NETWORK_ERROR_MESSAGE);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token, attempt]);

  // Any request (other than sign-in) that comes back 401 signs the user out.
  useEffect(() => {
    api.setUnauthorizedHandler(() => {
      if (!localStorage.getItem(TOKEN_STORAGE_KEY)) return;
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      setToken(null);
      setUser(null);
      notify.warning({ id: "session-expired", message: api.SESSION_EXPIRED_MESSAGE });
    });
    return () => api.setUnauthorizedHandler(null);
  }, []);

  function retryAuth() {
    setAuthError(null);
    setLoading(true);
    setAttempt((n) => n + 1);
  }

  async function login(email: string, password: string) {
    const { token: newToken, user: newUser } = await api.login(email, password);
    localStorage.setItem(TOKEN_STORAGE_KEY, newToken);
    setAuthError(null);
    setToken(newToken);
    setUser(newUser);
  }

  function logout() {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }

  return (
    <AuthContext.Provider value={{ token, user, loading, authError, retryAuth, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside an AuthProvider");
  return ctx;
}

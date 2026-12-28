import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import * as api from "../api";
import { forgetEverything } from "../lib/cache";
import { notify } from "../lib/notify";
import { finishMicrosoftSignIn, hasMicrosoftReply, isMicrosoftCancel, startMicrosoftSignIn } from "./microsoft";

const TOKEN_STORAGE_KEY = "marketing_agent_token";

const MICROSOFT_FAILED_MESSAGE = "Microsoft sign-in didn't finish. Please try again.";

interface AuthContextValue {
  token: string | null;
  user: api.User | null;
  loading: boolean;
  /** Set when /auth/me failed for a reason other than 401 (server slow or unreachable). */
  authError: string | null;
  /** Try /auth/me again after an authError. */
  retryAuth: () => void;
  login: (email: string, password: string) => Promise<void>;
  /** Send the browser to Microsoft; it comes back to /login, where the sign-in finishes. */
  loginWithMicrosoft: () => Promise<void>;
  /** True while leaving for Microsoft or while finishing the sign-in after it sends the browser back. */
  microsoftBusy: boolean;
  /** Why the last Microsoft sign-in failed, as a plain sentence. */
  microsoftError: string | null;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

// Microsoft's reply, swapped once per page load for the app's own token. React's
// development double-run of effects shares this promise instead of swapping twice.
let microsoftExchange: Promise<api.LoginResponse | null> | null = null;

function exchangeMicrosoftReply(): Promise<api.LoginResponse | null> {
  if (!microsoftExchange) {
    microsoftExchange = finishMicrosoftSignIn().then((idToken) =>
      idToken ? api.loginWithMicrosoft(idToken) : null,
    );
  }
  return microsoftExchange;
}

// The backend's own sentence ("Use your Dynatech Microsoft account."), the shared
// network message, or one sentence for anything Microsoft reported. Null when the
// person cancelled on purpose.
function microsoftErrorMessage(err: unknown): string | null {
  if (err instanceof api.ApiError) return err.message;
  if (isMicrosoftCancel(err)) return null;
  return MICROSOFT_FAILED_MESSAGE;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_STORAGE_KEY));
  const [user, setUser] = useState<api.User | null>(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [microsoftBusy, setMicrosoftBusy] = useState(hasMicrosoftReply);
  const [microsoftError, setMicrosoftError] = useState<string | null>(null);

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
          forgetEverything();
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

  // Back from Microsoft: finish the sign-in. Nothing to do on other page loads.
  useEffect(() => {
    if (!microsoftExchange && !hasMicrosoftReply()) return;
    let cancelled = false;
    exchangeMicrosoftReply()
      .then((result) => {
        if (!cancelled && result) signedIn(result);
      })
      .catch((err) => {
        if (!cancelled) setMicrosoftError(microsoftErrorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setMicrosoftBusy(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Any request (other than sign-in) that comes back 401 signs the user out.
  useEffect(() => {
    api.setUnauthorizedHandler(() => {
      forgetEverything();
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

  function signedIn({ token: newToken, user: newUser }: api.LoginResponse) {
    forgetEverything();
    localStorage.setItem(TOKEN_STORAGE_KEY, newToken);
    setAuthError(null);
    setToken(newToken);
    setUser(newUser);
  }

  async function login(email: string, password: string) {
    signedIn(await api.login(email, password));
  }

  async function loginWithMicrosoft() {
    setMicrosoftError(null);
    setMicrosoftBusy(true);
    try {
      // Leaves the page; the busy state stays on until the browser is gone.
      await startMicrosoftSignIn();
    } catch (err) {
      setMicrosoftError(microsoftErrorMessage(err));
      setMicrosoftBusy(false);
    }
  }

  function logout() {
    forgetEverything();
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        loading: loading || microsoftBusy,
        authError,
        retryAuth,
        login,
        loginWithMicrosoft,
        microsoftBusy,
        microsoftError,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside an AuthProvider");
  return ctx;
}

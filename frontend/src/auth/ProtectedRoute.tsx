import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "./AuthContext";
import ServerUnavailable from "./ServerUnavailable";

export default function ProtectedRoute({ children, roles }: { children: ReactNode; roles?: string[] }) {
  const { token, user, loading, authError, retryAuth } = useAuth();

  if (loading) return <div className="centered-page">Loading...</div>;
  if (!token) return <Navigate to="/login" replace />;
  // Signed in, but the account couldn't be loaded (server slow or unreachable):
  // stay signed in and offer a retry instead of signing out.
  if (!user && authError) return <ServerUnavailable message={authError} onRetry={retryAuth} />;
  if (roles && (!user || !roles.includes(user.role))) return <Navigate to="/" replace />;
  return <>{children}</>;
}

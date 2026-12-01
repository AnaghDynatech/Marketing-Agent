import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "./AuthContext";

export default function ProtectedRoute({ children, roles }: { children: ReactNode; roles?: string[] }) {
  const { token, user, loading } = useAuth();

  if (loading) return <div className="centered-page">Loading...</div>;
  if (!token) return <Navigate to="/login" replace />;
  if (roles && (!user || !roles.includes(user.role))) return <Navigate to="/" replace />;
  return <>{children}</>;
}

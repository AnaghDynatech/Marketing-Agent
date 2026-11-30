import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "./AuthContext";

export default function ProtectedRoute({ children }: { children: ReactNode }) {
  const { token, loading } = useAuth();

  if (loading) return <div className="centered-page">Loading...</div>;
  if (!token) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

import { Routes, Route } from "react-router-dom";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Topics from "./pages/Topics";
import Videos from "./pages/Videos";
import SavedVideos from "./pages/SavedVideos";
import ContentPage from "./pages/Content";
import ContentPostDetail from "./pages/ContentPostDetail";
import Approved from "./pages/Approved";
import Assets from "./pages/Assets";
import Sources from "./pages/Sources";
import Approvals from "./pages/Approvals";
import VideoApprovals from "./pages/VideoApprovals";
import Admin from "./pages/Admin";
import ActivityLog from "./pages/ActivityLog";
import Assistant from "./pages/Assistant";
import AssistantUsage from "./pages/AssistantUsage";
import CanvasEditPage from "./pages/CanvasEditPage";
import ProtectedRoute from "./auth/ProtectedRoute";
import AppLayout from "./layout/AppLayout";

function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      {/* Own top-level route (no AppLayout sidebar/topbar) - opened as a
          separate browser window via window.open, not linked from the
          sidebar, so the canvas editor gets the full window. */}
      <Route
        path="/canvas-edit"
        element={
          <ProtectedRoute>
            <CanvasEditPage />
          </ProtectedRoute>
        }
      />
      <Route
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >
        <Route path="/" element={<Dashboard />} />
        <Route path="/topics" element={<Topics />} />
        <Route path="/videos" element={<Videos />} />
        <Route path="/content" element={<ContentPage />} />
        <Route path="/content/posts/:postId" element={<ContentPostDetail />} />
        <Route path="/assistant" element={<Assistant />} />
        <Route path="/assistant/:chatId" element={<Assistant />} />
        <Route path="/approved" element={<Approved />} />
        <Route
          path="/approvals"
          element={
            <ProtectedRoute roles={["marketing_head", "director", "admin"]}>
              <Approvals />
            </ProtectedRoute>
          }
        />
        <Route
          path="/video-approvals"
          element={
            <ProtectedRoute roles={["marketing_head", "director", "admin"]}>
              <VideoApprovals />
            </ProtectedRoute>
          }
        />
        <Route path="/saved-videos" element={<SavedVideos />} />
        <Route path="/assets" element={<Assets />} />
        <Route path="/sources" element={<Sources />} />
        <Route
          path="/admin"
          element={
            <ProtectedRoute roles={["admin"]}>
              <Admin />
            </ProtectedRoute>
          }
        />
        <Route
          path="/activity-log"
          element={
            <ProtectedRoute roles={["admin"]}>
              <ActivityLog />
            </ProtectedRoute>
          }
        />
        <Route
          path="/assistant-usage"
          element={
            <ProtectedRoute roles={["admin"]}>
              <AssistantUsage />
            </ProtectedRoute>
          }
        />
      </Route>
    </Routes>
  );
}

export default App;

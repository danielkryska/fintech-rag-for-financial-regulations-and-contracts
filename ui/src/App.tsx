import { useEffect, useRef, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AdminRoute } from "./auth/AdminRoute";
import { AuthProvider } from "./auth/AuthProvider";
import { ProtectedRoute } from "./auth/ProtectedRoute";
import { userManager } from "./auth/userManager";
import { AppLayout } from "./components/AppLayout";
import { ChatPage } from "./pages/ChatPage";
import { FilesPage } from "./pages/FilesPage";
import { UploadPage } from "./pages/UploadPage";

function PopupCallbackPage() {
  const [failed, setFailed] = useState(false);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) {
      return;
    }
    started.current = true;
    void userManager.signinPopupCallback().catch(() => setFailed(true));
  }, []);

  return (
    <main className="centered-page">
      <p role="status">
        {failed ? "Sign-in failed. You can close this window." : "Completing sign-in..."}
      </p>
    </main>
  );
}

function SilentCallbackPage() {
  const started = useRef(false);

  useEffect(() => {
    if (started.current) {
      return;
    }
    started.current = true;
    void userManager.signinSilentCallback();
  }, []);

  return null;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/auth/popup-callback" element={<PopupCallbackPage />} />
      <Route path="/auth/silent-callback" element={<SilentCallbackPage />} />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >
        <Route index element={<Navigate to="/chat" replace />} />
        <Route path="chat" element={<ChatPage />} />
        <Route path="files" element={<FilesPage />} />
        <Route
          path="upload"
          element={
            <AdminRoute>
              <UploadPage />
            </AdminRoute>
          }
        />
        <Route path="*" element={<Navigate to="/chat" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AuthProvider>
  );
}

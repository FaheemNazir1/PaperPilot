import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { AppLayout } from './components/layout/AppLayout';
import { ProtectedRoute } from './components/auth/ProtectedRoute';
import { ToastProvider } from './context/ToastContext';
import { AuthProvider } from './contexts/AuthContext';
import { LibraryProvider } from './contexts/LibraryContext';

const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const PapersPage = lazy(() => import('./pages/PapersPage').then((m) => ({ default: m.PapersPage })));
const UploadPage = lazy(() => import('./pages/UploadPage').then((m) => ({ default: m.UploadPage })));
const SummarizerPage = lazy(() => import('./pages/SummarizerPage').then((m) => ({ default: m.SummarizerPage })));
const LiteratureReviewPage = lazy(() =>
  import('./pages/LiteratureReviewPage').then((m) => ({ default: m.LiteratureReviewPage })),
);
const AssistantPage = lazy(() => import('./pages/AssistantPage').then((m) => ({ default: m.AssistantPage })));
const SettingsPage = lazy(() => import('./pages/SettingsPage').then((m) => ({ default: m.SettingsPage })));
const DiagnosticsPage = lazy(() => import('./pages/DiagnosticsPage').then((m) => ({ default: m.DiagnosticsPage })));
const LoginPage = lazy(() => import('./pages/LoginPage').then((m) => ({ default: m.LoginPage })));
const GuestSummarizerPage = lazy(() =>
  import('./pages/GuestSummarizerPage').then((m) => ({ default: m.GuestSummarizerPage })),
);

const PageLoader: React.FC = () => (
  <div className="flex min-h-[45vh] items-center justify-center gap-2 text-sm text-[#737D8C]">
    <Loader2 className="h-4 w-4 animate-spin text-[#35415A]" />
    <span>Loading workspace…</span>
  </div>
);

function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <BrowserRouter>
          <Suspense fallback={<PageLoader />}>
            <Routes>
              <Route path="/login" element={<LoginPage initialMode="signin" />} />
              <Route path="/register" element={<LoginPage initialMode="signup" />} />
              <Route path="/forgot-password" element={<LoginPage initialMode="reset" />} />
              <Route path="/guest" element={<GuestSummarizerPage />} />
              <Route path="/guest/summary" element={<GuestSummarizerPage />} />

              <Route
                element={
                  <ProtectedRoute>
                    <LibraryProvider>
                      <AppLayout />
                    </LibraryProvider>
                  </ProtectedRoute>
                }
              >
                <Route index element={<Navigate to="/dashboard" replace />} />
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/papers" element={<PapersPage />} />
                <Route path="/upload" element={<UploadPage />} />
                <Route path="/summarizer" element={<SummarizerPage />} />
                <Route path="/literature-review" element={<LiteratureReviewPage />} />
                <Route path="/compare" element={<Navigate to="/literature-review?mode=comparative" replace />} />
                <Route path="/research-gaps" element={<Navigate to="/literature-review?mode=gaps" replace />} />
                <Route path="/assistant" element={<AssistantPage />} />
                <Route path="/settings" element={<SettingsPage />} />
                <Route path="/diagnostics" element={<DiagnosticsPage />} />
                <Route path="*" element={<Navigate to="/dashboard" replace />} />
              </Route>
            </Routes>
          </Suspense>
        </BrowserRouter>
      </ToastProvider>
    </AuthProvider>
  );
}

export default App;

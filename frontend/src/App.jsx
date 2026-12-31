
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
} from "react-router-dom"

import { AuthProvider, useAuth } from "./context/AuthContext"

import Login from "./pages/Login"
import Register from "./pages/Register"
import DashboardLayout from "./layouts/DashboardLayout"
import DashboardOverview from "./pages/dashboard/DashboardOverview"
import Documents from "./pages/Documents"
import KnowledgeBase from "./pages/KnowledgeBase"
import KnowledgeBaseDetail from "./pages/KnowledgeBaseDetail"
import MemorySettings from "./pages/MemorySettings"
import Settings from "./pages/Settings"
import Pricing from "./pages/Pricing"
import Docs from "./pages/Docs"
import Help from "./pages/Help"
import Chat from "./pages/Chat"
import Home from "./pages/Home"
import AgentsPage from "./pages/AgentsPage"
import AgentHistoryPage from "./pages/AgentHistoryPage"
import UnifiedWorkflowPage from "./pages/UnifiedWorkflowPage"
import DebuggingPage from "./pages/DebuggingPage"
import RepairWorkspacePage from "./pages/RepairWorkspacePage"
import RepairHistoryPage from "./pages/RepairHistoryPage"
import PatchReviewPage from "./pages/PatchReviewPage"
import ProtectedRoute from "./components/ProtectedRoute"
import { Toaster } from "react-hot-toast"

function GuestRoute({ children }) {
  const { user, loading } = useAuth()

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#09090f] text-white">
        Loading...
      </div>
    )
  }

  return user ? (
    <Navigate to="/dashboard" replace />
  ) : (
    children
  )
}

function AppRoutes() {
  const { loading } = useAuth()

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#09090f] text-white">
        Loading ChatGenius AI...
      </div>
    )
  }

  return (
    <Routes>
      <Route
        path="/"
        element={
          <Home />
        }
      />

      <Route
        path="/login"
        element={
          <GuestRoute>
            <Login />
          </GuestRoute>
        }
      />

      <Route
        path="/register"
        element={
          <GuestRoute>
            <Register />
          </GuestRoute>
        }
      />

      <Route element={<ProtectedRoute />}>
        <Route element={<DashboardLayout />}>
          <Route
            path="/dashboard"
            element={<DashboardOverview />}
          />
        </Route>
        <Route
          path="/documents"
          element={<Documents />}
        />
        <Route
          path="/knowledge-bases"
          element={<KnowledgeBase />}
        />
        <Route
          path="/knowledge-bases/:id"
          element={<KnowledgeBaseDetail />}
        />
        <Route
          path="/memory"
          element={<MemorySettings />}
        />
        <Route
          path="/settings"
          element={<Settings />}
        />
        <Route
          path="/chat"
          element={<Chat />}
        />
        <Route
          path="/agents"
          element={<AgentsPage />}
        />
        <Route
          path="/agents/history"
          element={<AgentHistoryPage />}
        />
        <Route
          path="/agents/workflows"
          element={<UnifiedWorkflowPage />}
        />
        <Route
          path="/agents/patches/:proposalId"
          element={<PatchReviewPage />}
        />
        <Route
          path="/debugging"
          element={<DebuggingPage />}
        />
        <Route
          path="/pricing"
          element={<Pricing />}
        />
        <Route
          path="/docs"
          element={<Docs />}
        />
        <Route
          path="/help"
          element={<Help />}
        />
        <Route
          path="/repair"
          element={<RepairWorkspacePage />}
        />
        <Route
          path="/repair/history"
          element={<RepairHistoryPage />}
        />
      </Route>

      <Route
        path="*"
        element={<Navigate to="/" replace />}
      />
    </Routes>
  )
}

export default function App() {
  return (
    <>
      <Toaster position="top-right" />
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </>
  )
}

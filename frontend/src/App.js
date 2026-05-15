import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeProvider } from "./context/ThemeContext";
import Login from "./pages/Login";
import AppLayout from "./components/AppLayout";
import Dashboard from "./pages/Dashboard";
import Inbox from "./pages/Inbox";
import Drafts from "./pages/Drafts";
import Companies from "./pages/Companies";
import Settings from "./pages/Settings";
import Marketing from "./pages/Marketing";
import MarketingNew from "./pages/MarketingNew";
import MarketingDetail from "./pages/MarketingDetail";

const Protected = ({ children }) => {
  const { user, loading } = useAuth();
  if (loading) return <div className="p-8 text-sm">Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  return children;
};

function App() {
  return (
    <div className="App">
      <ThemeProvider>
        <AuthProvider>
          <BrowserRouter>
            <Toaster position="top-right" richColors />
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<Protected><AppLayout /></Protected>}>
                <Route path="/" element={<Dashboard />} />
                <Route path="/inbox" element={<Inbox />} />
                <Route path="/drafts" element={<Drafts />} />
                <Route path="/marketing" element={<Marketing />} />
                <Route path="/marketing/new" element={<MarketingNew />} />
                <Route path="/marketing/:id" element={<MarketingDetail />} />
                <Route path="/companies" element={<Companies />} />
                <Route path="/settings" element={<Settings />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </ThemeProvider>
    </div>
  );
}

export default App;

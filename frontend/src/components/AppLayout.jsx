import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useState } from "react";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import { api } from "../lib/api";
import { toast } from "sonner";
import { LayoutDashboard, Inbox, FileEdit, Building2, Settings, LogOut, Mail, Trash2, X, Megaphone, Sun, Moon } from "lucide-react";

const NavItem = ({ to, icon: Icon, label, testid }) => (
  <NavLink
    to={to}
    end={to === "/"}
    data-testid={testid}
    className={({ isActive }) =>
      `flex items-center gap-3 px-4 py-2.5 text-sm font-medium border-l-2 transition-colors ${
        isActive
          ? "border-[--accent-primary] bg-[--bg-secondary] text-[--text-primary]"
          : "border-transparent text-[--text-secondary] hover:bg-[--bg-secondary] hover:text-[--text-primary]"
      }`
    }
  >
    <Icon size={16} strokeWidth={2} />
    <span>{label}</span>
  </NavLink>
);

export default function AppLayout() {
  const { user, logout, refresh } = useAuth();
  const { theme, toggle: toggleTheme } = useTheme();
  const nav = useNavigate();
  const [showReset, setShowReset] = useState(false);
  const [forgetCreds, setForgetCreds] = useState(false);
  const [resetting, setResetting] = useState(false);

  const handleLogout = () => { logout(); nav("/login"); };
  const handleReset = async () => {
    setResetting(true);
    try {
      const { data } = await api.post("/reset", { forget_credentials: forgetCreds });
      toast.success("All data wiped");
      setShowReset(false);
      setForgetCreds(false);
      if (data.logout_required) { logout(); nav("/login"); }
      else { await refresh(); window.location.reload(); }
    } catch (e) {
      toast.error(e.response?.data?.detail || "Reset failed");
    } finally { setResetting(false); }
  };

  return (
    <div className="min-h-screen flex bg-[--bg-primary]" data-testid="app-layout">
      <aside className="w-64 shrink-0 bg-[--bg-primary] border-r border-[--border-color] flex flex-col">
        <div className="px-6 py-7 border-b border-[--border-color]">
          <div className="flex items-center gap-2">
            <div className="w-7 h-7 bg-[--accent-primary] flex items-center justify-center">
              <Mail size={16} className="text-white" />
            </div>
            <div>
              <div className="font-display text-base leading-none">WingMan</div>
            </div>
          </div>
        </div>
        <nav className="flex-1 py-4 space-y-0.5">
          <NavItem to="/" icon={LayoutDashboard} label="Dashboard" testid="nav-dashboard" />
          <NavItem to="/inbox" icon={Inbox} label="Mailbox" testid="nav-inbox" />
          <NavItem to="/drafts" icon={FileEdit} label="Drafts" testid="nav-drafts" />
          <NavItem to="/marketing" icon={Megaphone} label="Marketing" testid="nav-marketing" />
          <NavItem to="/companies" icon={Building2} label="Companies" testid="nav-companies" />
          <NavItem to="/settings" icon={Settings} label="Settings" testid="nav-settings" />
        </nav>
        <div className="border-t border-[--border-color] p-4 space-y-3">
          <button data-testid="theme-toggle-button" onClick={toggleTheme} className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 text-xs font-semibold border border-[--border-color] hover:bg-[--bg-secondary] transition-colors">
            {theme === "dark" ? <Sun size={13} /> : <Moon size={13} />}
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </button>
          <button data-testid="reset-data-button" onClick={() => setShowReset(true)} className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 text-xs font-semibold text-[--accent-alert] border border-[--accent-alert] hover:bg-red-50 transition-colors">
            <Trash2 size={13} /> Reset all data
          </button>
          <div className="flex items-center justify-between">
            <div className="min-w-0">
              <div className="text-xs label-cap mb-0.5">Signed in</div>
              <div className="text-xs font-mono truncate">{user?.yandex_email}</div>
            </div>
            <button data-testid="logout-button" onClick={handleLogout} className="p-2 hover:bg-[--bg-secondary]" title="Logout">
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>
      <main className="flex-1 min-w-0">
        <Outlet />
      </main>

      {showReset && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm z-50 flex items-center justify-center p-6" data-testid="reset-modal">
          <div className="bg-white border border-[--border-color] w-full max-w-md">
            <div className="flex items-center justify-between px-6 py-4 border-b border-[--border-color]">
              <h2 className="font-display text-lg">Reset all data?</h2>
              <button onClick={() => setShowReset(false)} className="p-1 hover:bg-[--bg-secondary]"><X size={16} /></button>
            </div>
            <div className="p-6 space-y-4">
              <p className="text-sm text-[--text-secondary]">
                This deletes <strong>all locally cached</strong> emails, threads, drafts, companies, and your learned writing style. Your real Yandex mailbox is <strong>not</strong> affected.
              </p>
              <label className="flex items-start gap-3 text-sm cursor-pointer">
                <input type="checkbox" checked={forgetCreds} onChange={(e) => setForgetCreds(e.target.checked)} className="mt-0.5" data-testid="reset-forget-creds-checkbox" />
                <span>Also forget my Yandex credentials and sign me out.</span>
              </label>
            </div>
            <div className="flex gap-3 px-6 py-4 border-t border-[--border-color]">
              <button onClick={() => setShowReset(false)} className="btn-secondary flex-1">Cancel</button>
              <button data-testid="reset-confirm-button" onClick={handleReset} disabled={resetting} className="btn-primary flex-1 !bg-[--accent-alert] !border-[--accent-alert]">
                {resetting ? "Wiping…" : "Yes, reset"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { LayoutDashboard, Inbox, FileEdit, Building2, Settings, LogOut, Mail } from "lucide-react";

const NavItem = ({ to, icon: Icon, label, testid }) => (
  <NavLink
    to={to}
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
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const handleLogout = () => { logout(); nav("/login"); };

  return (
    <div className="min-h-screen flex bg-[--bg-primary]" data-testid="app-layout">
      <aside className="w-64 shrink-0 bg-white border-r border-[--border-color] flex flex-col">
        <div className="px-6 py-7 border-b border-[--border-color]">
          <div className="flex items-center gap-2">
            <div className="w-7 h-7 bg-[--accent-primary] flex items-center justify-center">
              <Mail size={16} className="text-white" />
            </div>
            <div>
              <div className="font-display text-base leading-none">MAILSENSE</div>
              <div className="label-cap mt-1">Yandex AI Parser</div>
            </div>
          </div>
        </div>
        <nav className="flex-1 py-4 space-y-0.5">
          <NavItem to="/" icon={LayoutDashboard} label="Dashboard" testid="nav-dashboard" />
          <NavItem to="/inbox" icon={Inbox} label="Mailbox" testid="nav-inbox" />
          <NavItem to="/drafts" icon={FileEdit} label="Drafts" testid="nav-drafts" />
          <NavItem to="/companies" icon={Building2} label="Companies" testid="nav-companies" />
          <NavItem to="/settings" icon={Settings} label="Settings" testid="nav-settings" />
        </nav>
        <div className="border-t border-[--border-color] p-4">
          <div className="flex items-center justify-between">
            <div className="min-w-0">
              <div className="text-sm font-semibold truncate">{user?.name}</div>
              <div className="text-xs text-[--text-tertiary] truncate">{user?.email}</div>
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
    </div>
  );
}

import { useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { toast } from "sonner";
import { Plug, Unplug, ExternalLink } from "lucide-react";

export default function Settings() {
  const { user, refresh } = useAuth();
  const [yandexEmail, setYandexEmail] = useState(user?.yandex_email || "");
  const [appPassword, setAppPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const connect = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post("/imap/connect", { yandex_email: yandexEmail, app_password: appPassword });
      toast.success("Yandex connected");
      setAppPassword("");
      await refresh();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Connection failed");
    } finally { setBusy(false); }
  };

  const disconnect = async () => {
    if (!window.confirm("Disconnect Yandex? Your synced data stays.")) return;
    await api.post("/imap/disconnect");
    toast.success("Disconnected");
    await refresh();
  };

  return (
    <div className="p-8 max-w-3xl" data-testid="settings-page">
      <div className="label-cap">Configuration</div>
      <h1 className="font-display text-3xl md:text-4xl mt-2 mb-8">Settings</h1>

      <div className="card-swiss" data-testid="yandex-card">
        <div className="flex items-start justify-between mb-6">
          <div>
            <div className="label-cap">Mail provider</div>
            <div className="font-display text-2xl mt-1">Yandex Mail</div>
            <div className="text-sm text-[--text-secondary] mt-2">
              Connect via IMAP using a Yandex <strong>App Password</strong>. We never send mail — only read inbox & sent, and write drafts.
            </div>
          </div>
          {user?.imap_connected ? (
            <span className="pill pill-green inline-flex items-center gap-1.5"><Plug size={12}/> Connected</span>
          ) : (
            <span className="pill pill-red inline-flex items-center gap-1.5"><Unplug size={12}/> Not connected</span>
          )}
        </div>

        {user?.imap_connected ? (
          <div className="space-y-4">
            <div className="bg-[--bg-secondary] border border-[--border-color] p-4 text-sm">
              <div className="label-cap mb-1">Connected as</div>
              <div className="font-mono">{user.yandex_email}</div>
            </div>
            <button data-testid="disconnect-yandex-button" onClick={disconnect} className="btn-secondary">Disconnect</button>
          </div>
        ) : (
          <form onSubmit={connect} className="space-y-4">
            <div>
              <label className="label-cap block mb-2">Yandex email</label>
              <input data-testid="yandex-email-input" type="email" required value={yandexEmail} onChange={(e) => setYandexEmail(e.target.value)} className="input-swiss" placeholder="you@yandex.com / yandex.ru" />
            </div>
            <div>
              <label className="label-cap block mb-2">App password</label>
              <input data-testid="yandex-password-input" type="password" required value={appPassword} onChange={(e) => setAppPassword(e.target.value)} className="input-swiss" placeholder="••••••••••••••••" />
              <a href="https://id.yandex.com/security/app-passwords" target="_blank" rel="noreferrer" className="text-xs text-[--accent-primary] underline-offset-4 hover:underline inline-flex items-center gap-1 mt-2">
                Generate Yandex App Password <ExternalLink size={11} />
              </a>
            </div>
            <button data-testid="connect-yandex-button" disabled={busy} className="btn-primary">{busy ? "Connecting…" : "Connect Yandex"}</button>
          </form>
        )}
      </div>

      <div className="card-swiss mt-6" data-testid="account-card">
        <div className="label-cap">Account</div>
        <div className="font-display text-2xl mt-1 mb-4">Profile</div>
        <div className="space-y-3 text-sm">
          <div className="flex justify-between border-b border-[--border-color] pb-3"><span className="label-cap">Name</span><span>{user?.name}</span></div>
          <div className="flex justify-between"><span className="label-cap">Email</span><span className="font-mono">{user?.email}</span></div>
        </div>
      </div>
    </div>
  );
}

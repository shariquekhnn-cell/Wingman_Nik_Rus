import { useAuth } from "../context/AuthContext";
import { useNavigate } from "react-router-dom";
import { Plug, LogOut, ExternalLink } from "lucide-react";

export default function Settings() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const signOut = () => { logout(); nav("/login"); };

  return (
    <div className="p-8 max-w-3xl" data-testid="settings-page">
      <div className="label-cap">Configuration</div>
      <h1 className="font-display text-3xl md:text-4xl mt-2 mb-8">Settings</h1>

      <div className="card-swiss" data-testid="yandex-card">
        <div className="flex items-start justify-between mb-6 gap-4 flex-wrap">
          <div>
            <div className="label-cap">Mail provider</div>
            <div className="font-display text-2xl mt-1">Yandex Mail</div>
            <div className="text-sm text-[--text-secondary] mt-2">
              You're signed in to Yandex via IMAP. We never send mail — only read inbox & sent, and write drafts.
            </div>
          </div>
          <span className="pill pill-green inline-flex items-center gap-1.5"><Plug size={12}/> Connected</span>
        </div>

        <div className="bg-[--bg-secondary] border border-[--border-color] p-4 text-sm mb-4">
          <div className="label-cap mb-1">Signed in as</div>
          <div className="font-mono">{user?.yandex_email}</div>
        </div>

        <div className="flex gap-3 flex-wrap">
          <button data-testid="signout-button" onClick={signOut} className="btn-secondary inline-flex items-center gap-2"><LogOut size={14} /> Sign out</button>
          <a href="https://id.yandex.com/security/app-passwords" target="_blank" rel="noreferrer" className="btn-secondary inline-flex items-center gap-2">
            Manage Yandex app passwords <ExternalLink size={12} />
          </a>
        </div>
      </div>

      <div className="card-swiss mt-6" data-testid="how-it-works-card">
        <div className="label-cap">How it works</div>
        <div className="font-display text-2xl mt-1 mb-4">Local-first</div>
        <ul className="text-sm text-[--text-secondary] space-y-2 list-disc pl-5">
          <li>Your Yandex app password is encrypted on this machine before being stored.</li>
          <li>Email content is sent to GPT-5.2 only when you click <strong>Analyze style</strong> or <strong>Generate / Regenerate draft</strong>.</li>
          <li>The <strong>Reset all data</strong> button (sidebar) wipes everything you've synced.</li>
          <li>Drafts are saved to your real Yandex Drafts folder — you send them from Yandex when ready.</li>
        </ul>
      </div>
    </div>
  );
}

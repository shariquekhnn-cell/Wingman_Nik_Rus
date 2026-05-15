import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { toast } from "sonner";
import { RefreshCw, AlertCircle, Sparkles, ArrowRight } from "lucide-react";
import { useNavigate } from "react-router-dom";

const KPI = ({ label, value, hint, testid }) => (
  <div className="card-swiss" data-testid={testid}>
    <div className="label-cap">{label}</div>
    <div className="font-display text-4xl mt-3 leading-none">{value ?? "—"}</div>
    {hint && <div className="text-xs text-[--text-tertiary] mt-2">{hint}</div>}
  </div>
);

export default function Dashboard() {
  const { user, refresh } = useAuth();
  const nav = useNavigate();
  const [stats, setStats] = useState(null);
  const [style, setStyle] = useState(null);
  const [syncing, setSyncing] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);

  const load = async () => {
    try {
      const [s, st] = await Promise.all([api.get("/stats"), api.get("/style")]);
      setStats(s.data);
      setStyle(st.data && Object.keys(st.data).length ? st.data : null);
    } catch {}
  };
  useEffect(() => { load(); }, []);

  const sync = async () => {
    if (!user?.imap_connected) { toast.error("Connect Yandex first in Settings"); return; }
    setSyncing(true);
    try {
      const { data } = await api.post("/mailbox/sync");
      toast.success(`Synced ${data.inbox + data.outbox} emails, ${data.companies} companies`);
      await load();
      await refresh();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Sync failed");
    } finally { setSyncing(false); }
  };

  const analyzeStyle = async () => {
    setAnalyzing(true);
    try {
      const { data } = await api.post("/style/analyze");
      setStyle(data);
      toast.success("Writing style analyzed");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed");
    } finally { setAnalyzing(false); }
  };

  return (
    <div className="p-8 max-w-[1400px] mx-auto" data-testid="dashboard-page">
      <div className="flex items-end justify-between mb-8">
        <div>
          <div className="label-cap">Control room</div>
          <h1 className="font-display text-4xl md:text-5xl mt-2">Dashboard</h1>
        </div>
        <div className="flex gap-3">
          <button data-testid="analyze-style-button" onClick={analyzeStyle} disabled={analyzing} className="btn-secondary inline-flex items-center gap-2">
            <Sparkles size={14} /> {analyzing ? "Analyzing…" : "Analyze style"}
          </button>
          <button data-testid="sync-mailbox-button" onClick={sync} disabled={syncing} className="btn-primary inline-flex items-center gap-2">
            <RefreshCw size={14} className={syncing ? "animate-spin" : ""} /> {syncing ? "Syncing…" : "Sync mailbox"}
          </button>
        </div>
      </div>

      {!user?.imap_connected && (
        <div className="border border-[--accent-alert] bg-red-50 p-4 mb-6 flex items-start gap-3" data-testid="imap-warning">
          <AlertCircle size={18} className="text-[--accent-alert] shrink-0 mt-0.5" />
          <div className="flex-1">
            <div className="font-semibold text-sm">Yandex mailbox not connected</div>
            <div className="text-xs text-[--text-secondary] mt-1">Connect your Yandex email with an App Password to start parsing.</div>
          </div>
          <button data-testid="go-settings-button" onClick={() => nav("/settings")} className="btn-primary inline-flex items-center gap-2">
            Settings <ArrowRight size={14} />
          </button>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        <KPI testid="kpi-total" label="Total emails" value={stats?.total_emails ?? 0} hint={stats?.last_synced_at ? `Synced ${new Date(stats.last_synced_at).toLocaleString()}` : "Never synced"} />
        <KPI testid="kpi-inbox" label="Inbox" value={stats?.inbox ?? 0} />
        <KPI testid="kpi-outbox" label="Outbox" value={stats?.outbox ?? 0} />
        <KPI testid="kpi-drafts" label="Drafts" value={stats?.drafts ?? 0} hint={`${stats?.companies ?? 0} companies tracked`} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="card-swiss" data-testid="writing-style-card">
          <div className="flex items-center justify-between mb-4">
            <div>
              <div className="label-cap">Writing style</div>
              <div className="font-display text-xl mt-1">Learned voice</div>
            </div>
            {style?.samples != null && <div className="pill pill-blue">{style.samples} samples</div>}
          </div>
          {!style ? (
            <div className="text-sm text-[--text-secondary]">
              No style profile yet. Sync your mailbox, then click <strong>Analyze style</strong>.
            </div>
          ) : (
            <div className="space-y-3 text-sm">
              {style.tone && <Row label="Tone" value={String(style.tone)} />}
              {style.formality && <Row label="Formality" value={`${style.formality}/5`} />}
              {style.avg_length && <Row label="Avg length" value={String(style.avg_length)} />}
              {style.greeting_style && <Row label="Greeting" value={String(style.greeting_style)} />}
              {style.signoff_style && <Row label="Sign-off" value={String(style.signoff_style)} />}
              {Array.isArray(style.languages_used) && <Row label="Languages" value={style.languages_used.join(", ")} />}
              {Array.isArray(style.common_phrases) && style.common_phrases.length > 0 && (
                <div>
                  <div className="label-cap mb-2">Common phrases</div>
                  <div className="flex flex-wrap gap-2">
                    {style.common_phrases.slice(0, 8).map((p, i) => <span key={i} className="pill">{String(p)}</span>)}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="card-swiss" data-testid="languages-card">
          <div className="label-cap mb-3">Language distribution</div>
          <div className="font-display text-xl mb-5">Across your mailbox</div>
          {!stats?.languages?.length ? (
            <div className="text-sm text-[--text-secondary]">Sync your mailbox to see language distribution.</div>
          ) : (
            <div className="space-y-3">
              {stats.languages.slice(0, 8).map((l, i) => {
                const max = stats.languages[0].count || 1;
                const pct = Math.max(4, Math.round((l.count / max) * 100));
                return (
                  <div key={i}>
                    <div className="flex justify-between text-xs mb-1">
                      <span className="font-mono uppercase">{l.language}</span>
                      <span className="text-[--text-tertiary]">{l.count}</span>
                    </div>
                    <div className="h-2 bg-[--bg-tertiary]">
                      <div className="h-full bg-[--accent-primary]" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const Row = ({ label, value }) => (
  <div className="flex items-start justify-between gap-4 py-2 border-b border-[--border-color] last:border-0">
    <span className="label-cap shrink-0">{label}</span>
    <span className="text-right text-[--text-primary]">{value}</span>
  </div>
);

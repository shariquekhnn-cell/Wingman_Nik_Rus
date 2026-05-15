import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { toast } from "sonner";
import { RefreshCw, Sparkles, ArrowRight } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { fmtLocal } from "../lib/dt";

const KPI = ({ label, value, hint, testid }) => (
  <div className="card-swiss" data-testid={testid}>
    <div className="label-cap">{label}</div>
    <div className="font-display text-4xl mt-3 leading-none">{value ?? "—"}</div>
    {hint && <div className="text-xs text-[--text-tertiary] mt-2">{hint}</div>}
  </div>
);

export default function Dashboard() {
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
    setSyncing(true);
    const beforeTotal = stats?.total_emails ?? 0;
    try {
      const { data } = await api.post("/mailbox/sync", null, { timeout: 300000 });
      toast.success(`Synced ${data.inbox + data.outbox} emails → ${data.threads} threads, ${data.companies} companies`);
      await load();
    } catch (e) {
      const code = e.response?.status;
      if (code === 502 || code === 504 || e.code === "ECONNABORTED") {
        toast.message("Sync is taking longer than usual — waiting for it to finish…", { duration: 6000 });
        let done = false;
        for (let i = 0; i < 30 && !done; i++) {
          await new Promise(r => setTimeout(r, 5000));
          try {
            const { data } = await api.get("/stats");
            if ((data.total_emails ?? 0) > beforeTotal) {
              setStats(data);
              toast.success(`Sync complete · ${data.total_emails} emails · ${data.threads} threads`);
              await load();
              done = true;
            }
          } catch {}
        }
        if (!done) {
          toast.error("Sync timed out", { description: "The server may still be processing. Refresh in a minute.", duration: 10000 });
        }
      } else {
        const detail = e.response?.data?.detail || e.message || "Sync failed";
        toast.error("Sync failed", { description: String(detail).slice(0, 400), duration: 10000 });
      }
    } finally { setSyncing(false); }
  };

  const analyzeStyle = async () => {
    if (!stats?.outbox) {
      toast.error("Sync your mailbox first — no sent emails to learn from yet.");
      return;
    }
    setAnalyzing(true);
    try {
      const { data } = await api.post("/style/analyze");
      setStyle(data);
      toast.success(`Style analyzed from ${data.samples} sent emails`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed");
    } finally { setAnalyzing(false); }
  };

  return (
    <div className="p-8 max-w-[1400px] mx-auto" data-testid="dashboard-page">
      <div className="flex items-end justify-between mb-8 flex-wrap gap-4">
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

      <div className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
        <KPI testid="kpi-total" label="Total emails" value={stats?.total_emails ?? 0} hint={stats?.last_synced_at ? `Synced ${fmtLocal(stats.last_synced_at)}` : "Never synced"} />
        <KPI testid="kpi-threads" label="Threads" value={stats?.threads ?? 0} />
        <KPI testid="kpi-inbox" label="Inbox" value={stats?.inbox ?? 0} />
        <KPI testid="kpi-outbox" label="Outbox" value={stats?.outbox ?? 0} />
        <KPI testid="kpi-drafts" label="Drafts" value={stats?.drafts ?? 0} hint={`${stats?.companies ?? 0} companies`} />
        <KPI testid="kpi-campaigns" label="Campaigns" value={stats?.campaigns ?? 0} />
      </div>

      {!stats?.total_emails && (
        <div className="card-swiss bg-[--bg-secondary] mb-6 flex items-center justify-between gap-4" data-testid="welcome-banner">
          <div>
            <div className="label-cap">Getting started</div>
            <p className="text-sm mt-2 max-w-xl">Click <strong>Sync mailbox</strong> to fetch your last 250 inbox + 250 sent emails from Yandex. Then click <strong>Analyze style</strong> so the AI can learn how you write.</p>
          </div>
          <button onClick={sync} disabled={syncing} className="btn-primary inline-flex items-center gap-2 shrink-0">
            <RefreshCw size={14} className={syncing ? "animate-spin" : ""} /> Sync now <ArrowRight size={14} />
          </button>
        </div>
      )}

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
                  <div className="label-cap mb-2 mt-3">Common phrases</div>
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

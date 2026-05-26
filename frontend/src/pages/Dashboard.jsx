import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { toast } from "sonner";
import { RefreshCw, Sparkles, ArrowRight, X } from "lucide-react";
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
  const [syncJob, setSyncJob] = useState(null); // {id, state, progress, message, counts}
  const [analyzing, setAnalyzing] = useState(false);

  const load = async () => {
    try {
      const [s, st] = await Promise.all([api.get("/stats"), api.get("/style")]);
      setStats(s.data);
      setStyle(st.data && Object.keys(st.data).length ? st.data : null);
    } catch (e) {
      console.error("Dashboard load failed:", e);
    }
  };

  // Poll an active sync job until it terminates
  const pollJob = async (jobId) => {
    setSyncing(true);
    let attempts = 0;
    let notFound404 = 0;
    const maxAttempts = 1200; // ~60 min for very large mailboxes
    while (attempts < maxAttempts) {
      attempts++;
      try {
        const { data } = await api.get(`/mailbox/sync/status/${jobId}`);
        notFound404 = 0;
        setSyncJob(data);
        if (data.state === "done") {
          const c = data.counts || {};
          toast.success(`Synced ${(c.inbox || 0) + (c.outbox || 0)} emails → ${c.threads || 0} threads, ${c.companies || 0} companies`);
          await load();
          break;
        }
        if (data.state === "cancelled") {
          toast.message("Sync cancelled — already-fetched emails saved", { duration: 6000 });
          await load();
          break;
        }
        if (data.state === "error") {
          toast.error("Sync failed", { description: data.error || "Unknown error", duration: 10000 });
          break;
        }
      } catch (e) {
        const code = e.response?.status;
        if (code === 404) {
          notFound404 += 1;
          // After 5 consecutive 404s, assume the job was wiped by a backend restart
          if (notFound404 >= 5) {
            toast.error("Sync job was reset", { description: "The server restarted. Click Sync mailbox to resume.", duration: 10000 });
            break;
          }
        }
        // transient network — keep polling
      }
      // Refresh stats every 6s while syncing so KPI tiles tick up as emails stream in
      if (attempts % 2 === 0) {
        try {
          const { data: s } = await api.get("/stats");
          setStats(s);
        } catch (e) {
          console.error("Stats refresh failed:", e);
        }
      }
      await new Promise(r => setTimeout(r, 3000));
    }
    setSyncing(false);
    // Clear job display 2s after completion so user sees the final state briefly
    setTimeout(() => setSyncJob(null), 2500);
  };

  useEffect(() => {
    load();
    // Resume polling if a sync is already running from a previous session
    (async () => {
      try {
        const { data } = await api.get("/mailbox/sync/active");
        if (data && data.id) {
          setSyncJob(data);
          pollJob(data.id);
        }
      } catch (e) {
        console.error("Resume-poll check failed:", e);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const sync = async () => {
    if (syncing) return;
    setSyncing(true);
    try {
      const { data } = await api.post("/mailbox/sync");
      setSyncJob(data);
      toast.message("Sync started — running in the background", { duration: 3000 });
      pollJob(data.id);
    } catch (e) {
      setSyncing(false);
      const detail = e.response?.data?.detail || e.message || "Sync failed";
      toast.error("Could not start sync", { description: String(detail).slice(0, 400), duration: 10000 });
    }
  };

  const cancelSync = async () => {
    if (!syncJob?.id) return;
    try {
      const { data } = await api.post(`/mailbox/sync/cancel/${syncJob.id}`);
      // Backend now sets state=cancelled immediately, so the polling loop will exit on next tick
      setSyncJob(data);
      toast.success("Sync cancelled · already-fetched emails kept", { duration: 5000 });
    } catch (e) {
      // Fallback to force-kill
      try {
        await api.post("/mailbox/sync/force-kill-all");
        toast.success("Sync force-stopped");
      } catch {
        toast.error(e.response?.data?.detail || "Could not cancel");
      }
    }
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
          <h1 className="font-display text-4xl md:text-5xl">Dashboard</h1>
        </div>
        <div className="flex gap-3">
          <button data-testid="analyze-style-button" onClick={analyzeStyle} disabled={analyzing} className="btn-secondary inline-flex items-center gap-2">
            <Sparkles size={14} /> {analyzing ? "Analyzing…" : "Analyze style"}
          </button>
          {syncing && syncJob?.state !== "cancelling" ? (
            <>
              <button data-testid="cancel-sync-button" onClick={cancelSync} className="btn-secondary inline-flex items-center gap-2 wm-nudge">
                <X size={14} /> Cancel sync
              </button>
              <button data-testid="sync-mailbox-button" disabled className="btn-primary inline-flex items-center gap-2">
                <RefreshCw size={14} className="animate-spin" /> Syncing…
              </button>
            </>
          ) : (
            <button data-testid="sync-mailbox-button" onClick={sync} disabled={syncing} className="btn-primary inline-flex items-center gap-2">
              <RefreshCw size={14} className={syncing ? "animate-spin" : ""} /> {syncing ? (syncJob?.state === "cancelling" ? "Cancelling…" : "Syncing…") : "Sync mailbox"}
            </button>
          )}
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

      {syncJob && (
        <div className="card-swiss mb-6" data-testid="sync-progress-card">
          <div className="flex items-center justify-between mb-3">
            <div>
              <div className="label-cap">Sync in progress</div>
              <div className="font-display text-lg mt-1" data-testid="sync-progress-message">
                {syncJob.message || "Working…"}
              </div>
            </div>
            <div className="font-mono text-sm" data-testid="sync-progress-percent">
              {Math.max(0, Math.min(100, syncJob.progress || 0))}%
            </div>
          </div>
          <div className="h-2 bg-[--bg-tertiary] overflow-hidden">
            <div
              className="h-full bg-[--accent-primary] transition-all duration-500"
              style={{ width: `${Math.max(2, Math.min(100, syncJob.progress || 0))}%` }}
              data-testid="sync-progress-bar"
            />
          </div>
          {syncJob.counts && (syncJob.counts.inbox_fetched != null || syncJob.counts.outbox_fetched != null) && (
            <div className="mt-3 text-xs text-[--text-secondary] font-mono">
              {syncJob.counts.inbox_fetched != null && <span>inbox · {syncJob.counts.inbox_fetched} </span>}
              {syncJob.counts.outbox_fetched != null && <span>· sent · {syncJob.counts.outbox_fetched}</span>}
            </div>
          )}
          <div className="mt-2 text-xs text-[--text-tertiary]">
            You can close this tab — sync keeps running in the background.
          </div>
        </div>
      )}

      {!stats?.total_emails && null}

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
                    {style.common_phrases.slice(0, 8).map((p, i) => <span key={`${i}-${p}`} className="pill">{String(p)}</span>)}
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
              {stats.languages.slice(0, 8).map((l) => {
                const max = stats.languages[0].count || 1;
                const pct = Math.max(4, Math.round((l.count / max) * 100));
                return (
                  <div key={l.language || "unknown"}>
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

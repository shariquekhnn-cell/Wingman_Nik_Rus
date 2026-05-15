import { useEffect, useState, useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { toast } from "sonner";
import { Plus, BarChart3, Mail, MailCheck, Reply, AlertTriangle, RefreshCw, Trash2, Search } from "lucide-react";
import { fmtLocal } from "../lib/dt";

export default function Marketing() {
  const nav = useNavigate();
  const [campaigns, setCampaigns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/campaigns");
      setCampaigns(data);
    } catch { toast.error("Failed to load campaigns"); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);

  const refresh = async (id) => {
    try {
      await api.post(`/campaigns/${id}/refresh-stats`);
      toast.success("Stats refreshed");
      load();
    } catch { toast.error("Failed"); }
  };

  const remove = async (id) => {
    if (!window.confirm("Delete this campaign and all its drafts?")) return;
    await api.delete(`/campaigns/${id}`);
    toast.success("Deleted");
    load();
  };

  const filtered = useMemo(() => {
    if (!q.trim()) return campaigns;
    const ql = q.toLowerCase();
    return campaigns.filter(c => (c.name || "").toLowerCase().includes(ql) || (c.subject || "").toLowerCase().includes(ql));
  }, [campaigns, q]);

  return (
    <div className="p-8 max-w-[1400px] mx-auto" data-testid="marketing-page">
      <div className="flex items-end justify-between mb-8 flex-wrap gap-4">
        <div>
          <h1 className="font-display text-4xl md:text-5xl">Campaigns</h1>
        </div>
        <button data-testid="new-campaign-button" onClick={() => nav("/marketing/new")} className="btn-primary inline-flex items-center gap-2">
          <Plus size={14} /> New campaign
        </button>
      </div>

      {campaigns.length > 0 && (
        <div className="mb-4 max-w-md relative">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
          <input data-testid="campaigns-search-input" value={q} onChange={e => setQ(e.target.value)} placeholder="Search campaigns by name or subject…" className="input-swiss pl-9" />
        </div>
      )}

      {loading ? (
        <div className="card-swiss text-sm text-[--text-secondary]">Loading…</div>
      ) : campaigns.length === 0 ? (
        <div className="card-swiss text-center py-16" data-testid="no-campaigns">
          <BarChart3 size={32} className="mx-auto text-[--text-tertiary] mb-4" />
          <div className="font-display text-xl">No campaigns yet</div>
          <p className="text-sm text-[--text-secondary] mt-2">Create your first one to send personalized emails to multiple contacts.</p>
          <button onClick={() => nav("/marketing/new")} className="btn-primary mt-6">+ New campaign</button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="card-swiss text-sm text-[--text-secondary] text-center py-8">No campaigns match "{q}".</div>
      ) : (
        <div className="space-y-3">
          {filtered.map(c => {
            const s = c.stats || {};
            const replyRate = s.pushed_to_yandex ? Math.round(((s.replied || 0) / s.pushed_to_yandex) * 100) : 0;
            return (
              <div key={c.id} className="card-swiss" data-testid={`campaign-row-${c.id}`}>
                <div className="flex items-start justify-between gap-4 flex-wrap">
                  <div className="min-w-0 flex-1">
                    <Link to={`/marketing/${c.id}`} className="font-display text-xl hover:underline underline-offset-4">{c.name}</Link>
                    <div className="text-xs text-[--text-secondary] mt-1 font-mono">{fmtLocal(c.created_at)} · subject: "{c.subject}"</div>
                  </div>
                  <div className="flex items-center gap-3 flex-wrap text-sm">
                    <Metric icon={Mail} label="Drafts" value={s.total ?? 0} />
                    <Metric icon={MailCheck} label="Pushed" value={s.pushed_to_yandex ?? 0} />
                    <Metric icon={MailCheck} label="Sent" value={s.sent ?? 0} hint />
                    <Metric icon={Reply} label="Replied" value={s.replied ?? 0} accent />
                    <Metric icon={AlertTriangle} label="Bounced" value={s.bounced ?? 0} alert={!!s.bounced} />
                    <div className="pill pill-blue">{replyRate}% reply</div>
                    <button onClick={() => refresh(c.id)} className="p-2 hover:bg-[--bg-secondary]" title="Refresh stats" data-testid={`refresh-campaign-${c.id}`}>
                      <RefreshCw size={14} />
                    </button>
                    <button onClick={() => remove(c.id)} className="p-2 hover:bg-red-50 text-[--accent-alert]" title="Delete" data-testid={`delete-campaign-${c.id}`}>
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

const Metric = ({ icon: Icon, label, value, accent, alert, hint }) => (
  <div className={`flex items-center gap-2 text-xs ${alert ? "text-[--accent-alert]" : accent ? "text-[--accent-primary]" : hint ? "text-[--text-tertiary]" : "text-[--text-secondary]"}`}>
    <Icon size={12} />
    <span className="label-cap !text-[10px]">{label}</span>
    <span className="font-mono font-bold">{value}</span>
  </div>
);

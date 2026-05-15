import { useEffect, useState, useMemo } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { api } from "../lib/api";
import { toast } from "sonner";
import { RefreshCw, CloudUpload, Trash2, Save, Loader2, ArrowLeft, Reply, MailCheck, AlertTriangle, Mail, Search } from "lucide-react";
import { fmtLocal } from "../lib/dt";

export default function MarketingDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const [campaign, setCampaign] = useState(null);
  const [drafts, setDrafts] = useState([]);
  const [selected, setSelected] = useState(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [pushing, setPushing] = useState(false);
  const [q, setQ] = useState("");

  const load = async () => {
    try {
      const { data } = await api.get(`/campaigns/${id}`);
      setCampaign(data.campaign);
      setDrafts(data.drafts);
      if (data.drafts.length && !selected) pick(data.drafts[0]);
    } catch { toast.error("Failed to load"); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [id]);

  const pick = (d) => { setSelected(d); setSubject(d.subject || ""); setBody(d.body || ""); setInstructions(""); };

  const save = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      const { data } = await api.put(`/campaigns/${id}/drafts/${selected.id}`, { subject, body });
      setSelected(data);
      setDrafts(drafts.map(d => d.id === data.id ? data : d));
      toast.success("Saved");
    } catch { toast.error("Failed"); } finally { setBusy(false); }
  };

  const regenerate = async () => {
    if (!selected) return;
    setRegenerating(true);
    try {
      const { data } = await api.post(`/campaigns/${id}/drafts/${selected.id}/regenerate`, { instructions });
      setSelected(data);
      setSubject(data.subject); setBody(data.body); setInstructions("");
      setDrafts(drafts.map(d => d.id === data.id ? data : d));
      toast.success("Regenerated");
    } catch (e) { toast.error(e.response?.data?.detail || "Failed"); }
    finally { setRegenerating(false); }
  };

  const remove = async () => {
    if (!selected) return;
    if (!window.confirm("Delete this draft?")) return;
    await api.delete(`/campaigns/${id}/drafts/${selected.id}`);
    toast.success("Deleted");
    setSelected(null); setSubject(""); setBody(""); load();
  };

  const pushAll = async () => {
    if (!window.confirm(`Push all unpushed drafts (${drafts.filter(d => !d.saved_to_yandex).length}) to your Yandex Drafts folder?`)) return;
    setPushing(true);
    try {
      const { data } = await api.post(`/campaigns/${id}/push-all`, null, { timeout: 600000 });
      toast.success(`Pushed ${data.pushed} drafts${data.failed ? `, ${data.failed} failed` : ""}`);
      if (data.errors?.length) {
        console.warn("push errors:", data.errors);
        toast.message("Some failed", { description: data.errors.slice(0,3).map(e => `${e.to}: ${e.error}`).join("\n"), duration: 12000 });
      }
      load();
    } catch (e) {
      toast.error("Push failed", { description: e.response?.data?.detail || e.message, duration: 10000 });
    } finally { setPushing(false); }
  };

  const refreshStats = async () => {
    try {
      await api.post(`/campaigns/${id}/refresh-stats`);
      toast.success("Stats refreshed");
      load();
    } catch { toast.error("Failed"); }
  };

  const filteredDrafts = useMemo(() => {
    if (!q.trim()) return drafts;
    const ql = q.toLowerCase();
    return drafts.filter(d => (
      (d.to_name || "").toLowerCase().includes(ql) ||
      (d.to_addr || "").toLowerCase().includes(ql) ||
      (d.company || "").toLowerCase().includes(ql) ||
      (d.subject || "").toLowerCase().includes(ql) ||
      (d.body || "").toLowerCase().includes(ql)
    ));
  }, [drafts, q]);

  if (!campaign) return <div className="p-8 text-sm">Loading…</div>;

  const s = campaign.stats || {};
  const unpushed = drafts.filter(d => !d.saved_to_yandex).length;

  return (
    <div className="h-screen flex flex-col" data-testid="campaign-detail-page">
      <div className="px-8 pt-6 pb-4 border-b border-[--border-color]">
        <Link to="/marketing" className="inline-flex items-center gap-1 text-xs text-[--text-secondary] hover:text-[--text-primary] mb-3"><ArrowLeft size={12} /> Back to campaigns</Link>
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="min-w-0">
            <div className="label-cap">Campaign</div>
            <h1 className="font-display text-2xl md:text-3xl mt-1">{campaign.name}</h1>
            <div className="text-xs text-[--text-secondary] mt-1 font-mono">{fmtLocal(campaign.created_at)} · subject: "{campaign.subject}" · {campaign.language_mode} · {campaign.tone}</div>
          </div>
          <div className="flex gap-2 flex-wrap">
            <button onClick={refreshStats} className="btn-secondary inline-flex items-center gap-2" data-testid="refresh-stats-button"><RefreshCw size={14} /> Refresh stats</button>
            <button onClick={pushAll} disabled={pushing || !unpushed} className="btn-primary inline-flex items-center gap-2" data-testid="push-all-button">
              {pushing ? <Loader2 size={14} className="animate-spin" /> : <CloudUpload size={14} />} Push {unpushed} to Yandex Drafts
            </button>
          </div>
        </div>
        <div className="flex gap-6 mt-4 text-sm flex-wrap">
          <Stat icon={Mail} label="Drafts" value={s.total ?? 0} />
          <Stat icon={MailCheck} label="Pushed" value={s.pushed_to_yandex ?? 0} />
          <Stat icon={MailCheck} label="Sent" value={s.sent ?? 0} />
          <Stat icon={Reply} label="Replied" value={s.replied ?? 0} accent />
          <Stat icon={AlertTriangle} label="Bounced" value={s.bounced ?? 0} alert={!!s.bounced} />
        </div>
      </div>

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-5 min-h-0">
        <div className="lg:col-span-2 border-r border-[--border-color] overflow-y-auto">
          {drafts.length > 0 && (
            <div className="p-3 border-b border-[--border-color] relative bg-[--bg-primary] sticky top-0 z-10">
              <Search size={13} className="absolute left-6 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
              <input data-testid="campaign-contacts-search" value={q} onChange={e => setQ(e.target.value)} placeholder="Search contacts…" className="input-swiss pl-8 !py-2 text-xs" />
            </div>
          )}
          {drafts.length === 0 ? (
            <div className="p-8 text-sm text-[--text-secondary]">No drafts.</div>
          ) : filteredDrafts.length === 0 ? (
            <div className="p-8 text-sm text-[--text-secondary]">No matches for "{q}".</div>
          ) : filteredDrafts.map(d => (
            <button key={d.id} onClick={() => pick(d)} className={`w-full text-left px-5 py-4 border-b border-[--border-color] hover:bg-[--bg-secondary] ${selected?.id === d.id ? 'bg-[--bg-secondary]' : ''}`} data-testid={`campaign-draft-${d.id}`}>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold truncate">{d.to_name || d.to_addr}</div>
                  <div className="text-xs text-[--text-tertiary] truncate font-mono">{d.to_addr}</div>
                  <div className="text-xs text-[--text-secondary] truncate mt-1">{d.company}</div>
                </div>
                <div className="flex flex-col items-end gap-1 shrink-0">
                  <span className="pill pill-blue !py-0">{d.language}</span>
                  <StatusPill status={d.status} saved={d.saved_to_yandex} />
                </div>
              </div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 overflow-y-auto">
          {!selected ? (
            <div className="p-8 text-sm text-[--text-secondary]">Select a draft.</div>
          ) : (
            <div className="p-8">
              <div className="space-y-4">
                <div>
                  <label className="label-cap block mb-2">To</label>
                  <input value={`${selected.to_name || ''} <${selected.to_addr}>`} readOnly className="input-swiss bg-[--bg-secondary]" />
                </div>
                <div>
                  <label className="label-cap block mb-2">Subject</label>
                  <input value={subject} onChange={e => setSubject(e.target.value)} className="input-swiss" data-testid="campaign-draft-subject" />
                </div>
                <div>
                  <label className="label-cap block mb-2">Body — language: {selected.language}</label>
                  <textarea value={body} onChange={e => setBody(e.target.value)} rows={14} className="input-swiss font-mono text-sm leading-relaxed" data-testid="campaign-draft-body" />
                </div>
                <div>
                  <label className="label-cap block mb-2">Tell AI what to change (optional)</label>
                  <input value={instructions} onChange={e => setInstructions(e.target.value)} placeholder='e.g. "shorter", "more formal", "add a question about delivery"' className="input-swiss" data-testid="campaign-regen-instructions" />
                </div>
              </div>
              <div className="flex flex-wrap gap-3 mt-6">
                <button onClick={regenerate} disabled={regenerating || busy} className="btn-secondary inline-flex items-center gap-2" data-testid="campaign-regenerate-button">
                  {regenerating ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} Regenerate
                </button>
                <button onClick={save} disabled={busy} className="btn-secondary inline-flex items-center gap-2"><Save size={14} /> Save edits</button>
                <button onClick={remove} disabled={busy} className="btn-secondary inline-flex items-center gap-2 ml-auto !text-[--accent-alert]"><Trash2 size={14} /> Delete</button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const Stat = ({ icon: Icon, label, value, accent, alert }) => (
  <div className={`flex items-center gap-2 ${alert ? "text-[--accent-alert]" : accent ? "text-[--accent-primary]" : "text-[--text-secondary]"}`}>
    <Icon size={14} />
    <span className="label-cap">{label}</span>
    <span className="font-mono font-bold">{value}</span>
  </div>
);

const StatusPill = ({ status, saved }) => {
  if (status === "replied") return <span className="pill pill-green !py-0">Replied</span>;
  if (status === "bounced") return <span className="pill pill-red !py-0">Bounced</span>;
  if (status === "sent") return <span className="pill pill-blue !py-0">Sent</span>;
  if (saved) return <span className="pill !py-0">Pushed</span>;
  return <span className="pill !py-0">Pending</span>;
};

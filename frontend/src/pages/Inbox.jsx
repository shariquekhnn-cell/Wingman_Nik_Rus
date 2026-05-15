import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { toast } from "sonner";
import { Search, Sparkles, Loader2, ChevronDown, ChevronRight, ArrowRight } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { fmtLocal, fmtLocalDate } from "../lib/dt";

export default function Inbox() {
  const nav = useNavigate();
  const [threads, setThreads] = useState([]);
  const [tab, setTab] = useState("inbox");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState(null);
  const [full, setFull] = useState(null);
  const [loading, setLoading] = useState(true);
  const [drafting, setDrafting] = useState(false);
  const [expandedMsg, setExpandedMsg] = useState({});

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/threads", { params: { direction: tab, q: q || undefined } });
      setThreads(data);
      if (data.length) setSelected(prev => prev && data.find(d => d.id === prev.id) ? prev : data[0]);
      else setSelected(null);
    } catch (e) {
      toast.error("Failed to load threads");
    } finally { setLoading(false); }
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [tab]);

  useEffect(() => {
    if (!selected) { setFull(null); return; }
    api.get(`/threads/${selected.id}`).then(r => {
      setFull(r.data);
      // expand latest message by default
      const msgs = r.data.messages || [];
      if (msgs.length) setExpandedMsg({ [msgs.length - 1]: true });
    }).catch(() => setFull(null));
  }, [selected]);

  const generateDraft = async () => {
    if (!selected) return;
    setDrafting(true);
    try {
      const { data } = await api.post("/drafts/generate", { thread_id: selected.id });
      toast.success("Draft generated");
      nav(`/drafts?focus=${data.id}`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to generate");
    } finally { setDrafting(false); }
  };

  return (
    <div className="h-screen flex flex-col" data-testid="inbox-page">
      <div className="px-8 pt-8 pb-4 border-b border-[--border-color]">
        <div className="flex items-end justify-between flex-wrap gap-4">
          <div>
            <div className="label-cap">Mailbox · Threads</div>
            <h1 className="font-display text-3xl md:text-4xl mt-2">{tab === "inbox" ? "Inbox" : "Outbox"}</h1>
          </div>
          <div className="flex gap-6 border-b border-[--border-color]">
            <button data-testid="tab-inbox" onClick={() => setTab("inbox")} className={`pb-2 text-sm font-semibold ${tab==='inbox'?'border-b-2 border-[--accent-primary] text-[--text-primary]':'text-[--text-secondary]'}`}>Inbox</button>
            <button data-testid="tab-outbox" onClick={() => setTab("outbox")} className={`pb-2 text-sm font-semibold ${tab==='outbox'?'border-b-2 border-[--accent-primary] text-[--text-primary]':'text-[--text-secondary]'}`}>Outbox</button>
          </div>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); load(); }} className="mt-4 max-w-md relative">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
          <input data-testid="inbox-search-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search subject, sender, snippet…" className="input-swiss pl-9" />
        </form>
      </div>

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-5 min-h-0">
        <div className="lg:col-span-2 border-r border-[--border-color] overflow-y-auto">
          {loading ? (
            <div className="p-8 text-sm text-[--text-secondary]">Loading…</div>
          ) : threads.length === 0 ? (
            <div className="p-8 text-sm text-[--text-secondary]">No threads. Sync your mailbox from the Dashboard.</div>
          ) : threads.map((t) => (
            <button
              key={t.id}
              data-testid={`thread-row-${t.id}`}
              onClick={() => setSelected(t)}
              className={`w-full text-left px-5 py-4 border-b border-[--border-color] hover:bg-[--bg-secondary] ${selected?.id === t.id ? 'bg-[--bg-secondary]' : ''}`}
            >
              <div className="flex justify-between items-start gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <div className="text-sm font-semibold truncate">{t.other_party_name || t.other_party_addr}</div>
                    {t.message_count > 1 && <span className="pill !py-0 shrink-0">{t.message_count}</span>}
                  </div>
                  <div className="text-sm text-[--text-primary] truncate mt-0.5">{t.subject}</div>
                  <div className="text-xs text-[--text-tertiary] truncate mt-1">{t.last_snippet}</div>
                </div>
                <div className="flex flex-col items-end gap-1 shrink-0">
                  <span className="text-[10px] text-[--text-tertiary] font-mono">{fmtLocalDate(t.last_at)}</span>
                  <span className="pill pill-blue !py-0">{t.language}</span>
                </div>
              </div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 overflow-y-auto">
          {!full ? (
            <div className="p-8 text-sm text-[--text-secondary]">Select a thread to view.</div>
          ) : (
            <div>
              <div className="sticky top-0 bg-white border-b border-[--border-color] px-8 py-5 z-10">
                <div className="flex items-start justify-between gap-4 mb-3">
                  <div className="min-w-0">
                    <h2 className="font-display text-2xl leading-tight">{full.subject || "(no subject)"}</h2>
                    <div className="text-xs text-[--text-secondary] mt-2 font-mono">
                      With: {full.other_party_name || full.other_party_addr} · {full.message_count} message{full.message_count !== 1 ? "s" : ""}
                    </div>
                  </div>
                  <button
                    data-testid="generate-draft-button"
                    onClick={generateDraft}
                    disabled={drafting || !full.has_inbound}
                    title={!full.has_inbound ? "Thread has no inbound message to reply to" : ""}
                    className="btn-primary inline-flex items-center gap-2 shrink-0"
                  >
                    {drafting ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
                    {drafting ? "Drafting…" : "Generate draft"}
                    {!drafting && <ArrowRight size={14} />}
                  </button>
                </div>
                <div className="flex gap-2 flex-wrap">
                  <span className="pill pill-blue">{full.language}</span>
                  {full.has_inbound && <span className="pill">Inbound</span>}
                  {full.has_outbound && <span className="pill">Outbound</span>}
                </div>
              </div>
              <div className="p-6 space-y-3">
                {(full.messages || []).map((m, i) => {
                  const open = !!expandedMsg[i];
                  const isOutbound = m.direction === "outbox";
                  return (
                    <div key={i} className={`border border-[--border-color] ${isOutbound ? 'bg-[--bg-secondary]' : 'bg-white'}`} data-testid={`thread-message-${i}`}>
                      <button onClick={() => setExpandedMsg(p => ({ ...p, [i]: !p[i] }))} className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left">
                        <div className="flex items-center gap-3 min-w-0">
                          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                          <span className={`pill !py-0 ${isOutbound ? 'pill-blue' : ''}`}>{isOutbound ? 'YOU' : (m.from_name || m.from_addr || 'OTHER')}</span>
                          <span className="text-xs text-[--text-tertiary] font-mono truncate">{fmtLocal(m.sent_at)}</span>
                        </div>
                        <span className="text-xs text-[--text-tertiary] font-mono shrink-0 hidden md:inline">{m.language}</span>
                      </button>
                      {open && (
                        <div className="px-4 pb-4 border-t border-[--border-color]">
                          <div className="text-xs text-[--text-secondary] font-mono mb-3 mt-3">
                            {isOutbound ? `To: ${m.to_name || ''} <${m.to_addr}>` : `From: ${m.from_name || ''} <${m.from_addr}>`}
                          </div>
                          <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-[--text-primary]">{m.body}</pre>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

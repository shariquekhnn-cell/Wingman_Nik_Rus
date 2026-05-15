import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { toast } from "sonner";
import { Search, Sparkles, Loader2 } from "lucide-react";
import { useNavigate } from "react-router-dom";

export default function Inbox() {
  const nav = useNavigate();
  const [emails, setEmails] = useState([]);
  const [tab, setTab] = useState("inbox");
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState(null);
  const [full, setFull] = useState(null);
  const [loading, setLoading] = useState(true);
  const [drafting, setDrafting] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/emails", { params: { direction: tab, q: q || undefined } });
      setEmails(data);
      if (data.length && !selected) setSelected(data[0]);
    } catch (e) {
      toast.error("Failed to load emails");
    } finally { setLoading(false); }
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [tab]);

  useEffect(() => {
    if (!selected) { setFull(null); return; }
    api.get(`/emails/${selected.id}`).then(r => setFull(r.data)).catch(() => setFull(null));
  }, [selected]);

  const generateDraft = async () => {
    if (!selected) return;
    setDrafting(true);
    try {
      const { data } = await api.post("/drafts/generate", { email_id: selected.id });
      toast.success("Draft generated");
      nav(`/drafts?focus=${data.id}`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to generate");
    } finally { setDrafting(false); }
  };

  return (
    <div className="h-screen flex flex-col" data-testid="inbox-page">
      <div className="px-8 pt-8 pb-4 border-b border-[--border-color]">
        <div className="flex items-end justify-between">
          <div>
            <div className="label-cap">Mailbox</div>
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
          ) : emails.length === 0 ? (
            <div className="p-8 text-sm text-[--text-secondary]">No emails. Sync your mailbox from the Dashboard.</div>
          ) : emails.map((e) => (
            <button
              key={e.id}
              data-testid={`email-row-${e.id}`}
              onClick={() => setSelected(e)}
              className={`w-full text-left px-5 py-4 border-b border-[--border-color] hover:bg-[--bg-secondary] ${selected?.id === e.id ? 'bg-[--bg-secondary]' : ''}`}
            >
              <div className="flex justify-between items-start gap-3">
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold truncate">{tab === "inbox" ? (e.from_name || e.from_addr) : (e.to_name || e.to_addr)}</div>
                  <div className="text-sm text-[--text-primary] truncate mt-0.5">{e.subject || "(no subject)"}</div>
                  <div className="text-xs text-[--text-tertiary] truncate mt-1">{e.snippet}</div>
                </div>
                <div className="flex flex-col items-end gap-1 shrink-0">
                  <span className="text-[10px] text-[--text-tertiary] font-mono">{new Date(e.sent_at).toLocaleDateString()}</span>
                  <span className="pill pill-blue !py-0">{e.language}</span>
                </div>
              </div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-3 overflow-y-auto">
          {!full ? (
            <div className="p-8 text-sm text-[--text-secondary]">Select an email to view.</div>
          ) : (
            <div>
              <div className="sticky top-0 bg-white border-b border-[--border-color] px-8 py-5 z-10">
                <div className="flex items-start justify-between gap-4 mb-3">
                  <div className="min-w-0">
                    <h2 className="font-display text-2xl leading-tight">{full.subject || "(no subject)"}</h2>
                    <div className="text-xs text-[--text-secondary] mt-2 font-mono">
                      {tab === "inbox" ? "From" : "To"}: {full.from_name || full.to_name} &lt;{full.from_addr || full.to_addr}&gt; · {new Date(full.sent_at).toLocaleString()}
                    </div>
                  </div>
                  <button
                    data-testid="generate-draft-button"
                    onClick={generateDraft}
                    disabled={drafting || tab === "outbox"}
                    title={tab === "outbox" ? "Open an inbox email to draft a reply" : ""}
                    className="btn-primary inline-flex items-center gap-2 shrink-0"
                  >
                    {drafting ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
                    {drafting ? "Drafting…" : "Generate draft"}
                  </button>
                </div>
                <div className="flex gap-2">
                  <span className="pill pill-blue">{full.language}</span>
                  <span className="pill">{full.direction}</span>
                </div>
              </div>
              <div className="p-8">
                <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-[--text-primary]">{full.body}</pre>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

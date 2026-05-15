import { useEffect, useState, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { toast } from "sonner";
import { Save, CloudUpload, Trash2, FileEdit, RefreshCw, Loader2, Search } from "lucide-react";
import { fmtLocal } from "../lib/dt";

export default function Drafts() {
  const [drafts, setDrafts] = useState([]);
  const [selected, setSelected] = useState(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [q, setQ] = useState("");
  const [params] = useSearchParams();

  const load = async () => {
    const { data } = await api.get("/drafts");
    setDrafts(data);
    const focusId = params.get("focus");
    const target = focusId ? data.find(d => d.id === focusId) : null;
    if (target) pick(target);
    else if (data[0] && !selected) pick(data[0]);
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);

  const pick = (d) => { setSelected(d); setSubject(d.subject || ""); setBody(d.body || ""); setInstructions(""); };

  const save = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      const { data } = await api.put(`/drafts/${selected.id}`, { subject, body });
      setSelected(data);
      setDrafts(drafts.map(d => d.id === data.id ? data : d));
      toast.success("Draft updated");
    } catch { toast.error("Failed"); } finally { setBusy(false); }
  };

  const regenerate = async () => {
    if (!selected) return;
    setRegenerating(true);
    try {
      const { data } = await api.post(`/drafts/${selected.id}/regenerate`, { instructions: instructions || undefined, current_body: body });
      setSelected(data);
      setSubject(data.subject || "");
      setBody(data.body || "");
      setInstructions("");
      setDrafts(drafts.map(d => d.id === data.id ? data : d));
      toast.success("Draft regenerated");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to regenerate");
    } finally { setRegenerating(false); }
  };

  const saveToYandex = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      await api.put(`/drafts/${selected.id}`, { subject, body });
      await api.post(`/drafts/${selected.id}/save-to-yandex`);
      toast.success("Saved to Yandex Drafts folder");
      await load();
    } catch (e) {
      const detail = e.response?.data?.detail || e.message || "Failed";
      toast.error("Could not save draft to Yandex", { description: String(detail).slice(0, 400), duration: 10000 });
    } finally { setBusy(false); }
  };

  const remove = async () => {
    if (!selected) return;
    if (!window.confirm("Delete this draft?")) return;
    await api.delete(`/drafts/${selected.id}`);
    toast.success("Deleted");
    setSelected(null); setSubject(""); setBody("");
    load();
  };

  const removeOne = async (id, e) => {
    e.stopPropagation();
    if (!window.confirm("Delete this draft?")) return;
    await api.delete(`/drafts/${id}`);
    toast.success("Deleted");
    if (selected?.id === id) { setSelected(null); setSubject(""); setBody(""); }
    load();
  };

  const clearAll = async () => {
    if (!drafts.length) return;
    if (!window.confirm(`Delete ALL ${drafts.length} drafts? This cannot be undone.`)) return;
    try {
      const { data } = await api.delete("/drafts");
      toast.success(`Deleted ${data.deleted} drafts`);
      setSelected(null); setSubject(""); setBody("");
      load();
    } catch { toast.error("Failed to clear"); }
  };

  const filteredDrafts = useMemo(() => {
    if (!q.trim()) return drafts;
    const ql = q.toLowerCase();
    return drafts.filter(d => (
      (d.to_name || "").toLowerCase().includes(ql) ||
      (d.to_addr || "").toLowerCase().includes(ql) ||
      (d.subject || "").toLowerCase().includes(ql) ||
      (d.body || "").toLowerCase().includes(ql)
    ));
  }, [drafts, q]);

  return (
    <div className="h-screen flex flex-col" data-testid="drafts-page">
      <div className="px-8 pt-8 pb-5 border-b border-[--border-color]">
        <div className="flex items-end justify-between gap-4 flex-wrap">
          <div>
            <h1 className="font-display text-3xl md:text-4xl">Drafts</h1>
          </div>
          {drafts.length > 0 && (
            <button data-testid="clear-all-drafts-button" onClick={clearAll} className="btn-secondary inline-flex items-center gap-2 !text-[--accent-alert] !border-[--accent-alert] hover:!bg-red-50">
              <Trash2 size={14} /> Clear all {drafts.length} drafts
            </button>
          )}
        </div>
        {drafts.length > 0 && (
          <div className="mt-4 max-w-md relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
            <input data-testid="drafts-search-input" value={q} onChange={e => setQ(e.target.value)} placeholder="Search drafts by recipient, subject, body…" className="input-swiss pl-9" />
          </div>
        )}
      </div>

      <div className="flex-1 grid grid-cols-1 lg:grid-cols-5 min-h-0">
        <div className="lg:col-span-2 border-r border-[--border-color] overflow-y-auto">
          {drafts.length === 0 ? (
            <div className="p-8 text-sm text-[--text-secondary]">No drafts yet. Open a thread in Mailbox and click "Generate draft".</div>
          ) : filteredDrafts.length === 0 ? (
            <div className="p-8 text-sm text-[--text-secondary]">No drafts match "{q}".</div>
          ) : filteredDrafts.map(d => (
            <div
              key={d.id}
              data-testid={`draft-row-${d.id}`}
              onClick={() => pick(d)}
              className={`group w-full text-left px-5 py-4 border-b border-[--border-color] hover:bg-[--bg-secondary] cursor-pointer flex items-start justify-between gap-3 ${selected?.id === d.id ? 'bg-[--bg-secondary]' : ''}`}
            >
              <div className="min-w-0 flex-1">
                <div className="text-sm font-semibold truncate">To: {d.to_name || d.to_addr}</div>
                <div className="text-sm truncate mt-0.5">{d.subject}</div>
                <div className="text-xs text-[--text-tertiary] truncate mt-1">{d.body?.slice(0, 120)}</div>
              </div>
              <div className="flex flex-col items-end gap-1 shrink-0">
                <button data-testid={`draft-row-delete-${d.id}`} onClick={(e) => removeOne(d.id, e)} className="p-1 text-[--text-tertiary] hover:text-[--accent-alert] opacity-0 group-hover:opacity-100 transition-opacity" title="Delete">
                  <Trash2 size={12} />
                </button>
                <span className="pill pill-blue !py-0">{d.language}</span>
                {d.saved_to_yandex && <span className="pill pill-green !py-0">Saved</span>}
              </div>
            </div>
          ))}
        </div>

        <div className="lg:col-span-3 overflow-y-auto">
          {!selected ? (
            <div className="p-8 text-sm text-[--text-secondary] flex items-center gap-2">
              <FileEdit size={18} /> Select a draft to proofread.
            </div>
          ) : (
            <div className="p-8">
              <div className="card-swiss bg-[--bg-secondary] mb-6" data-testid="draft-context">
                <div className="label-cap mb-2">Original context</div>
                <div className="text-sm font-semibold">{selected.original_subject}</div>
                <div className="text-xs text-[--text-secondary] mt-1">{selected.original_snippet}</div>
                <div className="text-[10px] text-[--text-tertiary] mt-2 font-mono">Generated {fmtLocal(selected.created_at)}</div>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="label-cap block mb-2">To</label>
                  <input value={`${selected.to_name || ''} <${selected.to_addr}>`} readOnly className="input-swiss bg-[--bg-secondary]" />
                </div>
                <div>
                  <label className="label-cap block mb-2">Subject</label>
                  <input data-testid="draft-subject-input" value={subject} onChange={(e) => setSubject(e.target.value)} className="input-swiss" />
                </div>
                <div>
                  <label className="label-cap block mb-2">Body — language: {selected.language}</label>
                  <textarea data-testid="draft-body-textarea" value={body} onChange={(e) => setBody(e.target.value)} rows={14} className="input-swiss font-mono text-sm leading-relaxed" />
                </div>
                <div>
                  <label className="label-cap block mb-2">Tell AI what to change (optional)</label>
                  <input data-testid="regen-instructions-input" value={instructions} onChange={(e) => setInstructions(e.target.value)} placeholder='e.g. "make it shorter", "more formal", "add a question about pricing", "in Russian"' className="input-swiss" />
                </div>
              </div>

              <div className="flex flex-wrap gap-3 mt-6">
                <button data-testid="regenerate-draft-button" onClick={regenerate} disabled={regenerating || busy} className="btn-secondary inline-flex items-center gap-2">
                  {regenerating ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} {regenerating ? "Regenerating…" : "Regenerate"}
                </button>
                <button data-testid="save-draft-button" onClick={save} disabled={busy} className="btn-secondary inline-flex items-center gap-2"><Save size={14} /> Save edits</button>
                <button data-testid="save-to-yandex-button" onClick={saveToYandex} disabled={busy} className="btn-primary inline-flex items-center gap-2"><CloudUpload size={14} /> Save to Yandex Drafts</button>
                <button data-testid="delete-draft-button" onClick={remove} disabled={busy} className="btn-secondary inline-flex items-center gap-2 ml-auto !text-[--accent-alert]"><Trash2 size={14} /> Delete</button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

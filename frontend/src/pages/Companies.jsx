import { useEffect, useState } from "react";
import { api, API } from "../lib/api";
import { toast } from "sonner";
import { Download, Search, ChevronDown, ChevronRight, Mail } from "lucide-react";
import { fmtLocalDate } from "../lib/dt";

export default function Companies() {
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState("");
  const [expanded, setExpanded] = useState({});

  useEffect(() => { api.get("/companies").then(r => setRows(r.data)).catch(() => toast.error("Failed")); }, []);

  const filtered = q
    ? rows.filter(r => {
        const ql = q.toLowerCase();
        return (r.company + " " + r.domain).toLowerCase().includes(ql) ||
          (r.contacts || []).some(c => (c.name + " " + c.email).toLowerCase().includes(ql));
      })
    : rows;

  const exportCsv = () => {
    const token = localStorage.getItem("token");
    if (!token) return;
    window.open(`${API}/companies/export.csv?token=${encodeURIComponent(token)}`, "_blank");
  };

  return (
    <div className="p-8 max-w-[1400px] mx-auto" data-testid="companies-page">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="label-cap">Auto-extracted</div>
          <h1 className="font-display text-3xl md:text-4xl mt-2">Companies</h1>
          <p className="text-sm text-[--text-secondary] mt-2">{rows.length} companies tracked across your mailbox. Click a row to see all contacts.</p>
        </div>
        <button data-testid="export-csv-button" onClick={exportCsv} className="btn-primary inline-flex items-center gap-2">
          <Download size={14} /> Export CSV
        </button>
      </div>

      <div className="card-swiss !p-0">
        <div className="p-4 border-b border-[--border-color] relative max-w-md">
          <Search size={14} className="absolute left-7 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
          <input data-testid="companies-search-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search companies or contacts…" className="input-swiss pl-9" />
        </div>

        {filtered.length === 0 ? (
          <div className="p-12 text-center text-sm text-[--text-secondary]">No companies. Sync your mailbox first.</div>
        ) : (
          <div>
            <div className="grid grid-cols-[1fr_180px_80px_120px_40px] gap-4 px-5 py-3 border-b border-[--border-color] bg-[--bg-secondary]">
              <span className="label-cap">Company</span>
              <span className="label-cap">Domain</span>
              <span className="label-cap text-right">Emails</span>
              <span className="label-cap text-right">Last seen</span>
              <span></span>
            </div>
            {filtered.map(c => {
              const open = !!expanded[c.id];
              return (
                <div key={c.id} className="border-b border-[--border-color] last:border-0" data-testid={`company-row-${c.domain}`}>
                  <button onClick={() => setExpanded(p => ({ ...p, [c.id]: !p[c.id] }))} className="grid grid-cols-[1fr_180px_80px_120px_40px] gap-4 w-full text-left px-5 py-3 hover:bg-[--bg-secondary] items-center" data-testid={`company-toggle-${c.domain}`}>
                    <span className="font-semibold truncate">{c.company}</span>
                    <span className="font-mono text-xs text-[--text-secondary] truncate">{c.domain}</span>
                    <span className="font-mono text-right">{c.email_count}</span>
                    <span className="text-xs text-[--text-secondary] text-right">{fmtLocalDate(c.last_seen)}</span>
                    <span className="text-[--text-tertiary] justify-self-end">{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</span>
                  </button>
                  {open && (
                    <div className="bg-[--bg-secondary] border-t border-[--border-color] px-5 py-3" data-testid={`company-contacts-${c.domain}`}>
                      <div className="label-cap mb-2">{(c.contacts || []).length} contacts</div>
                      <div className="space-y-1.5">
                        {(c.contacts || []).map((x, i) => (
                          <div key={i} className="flex items-center gap-3 text-sm py-1.5 border-b border-[--border-color] last:border-0">
                            <Mail size={12} className="text-[--text-tertiary] shrink-0" />
                            <span className="font-medium min-w-0 truncate">{x.name || "(no name)"}</span>
                            <span className="font-mono text-xs text-[--text-tertiary] ml-auto">{x.email}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

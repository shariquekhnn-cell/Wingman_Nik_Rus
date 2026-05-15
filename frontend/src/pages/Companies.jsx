import { useEffect, useState } from "react";
import { api, API } from "../lib/api";
import { toast } from "sonner";
import { Download, Search } from "lucide-react";

export default function Companies() {
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState("");

  useEffect(() => { api.get("/companies").then(r => setRows(r.data)).catch(() => toast.error("Failed")); }, []);

  const filtered = q
    ? rows.filter(r => (r.company + " " + r.domain).toLowerCase().includes(q.toLowerCase()))
    : rows;

  const exportCsv = () => {
    const token = localStorage.getItem("token");
    if (!token) return;
    const url = `${API}/companies/export.csv?token=${encodeURIComponent(token)}`;
    window.open(url, "_blank");
  };

  return (
    <div className="p-8 max-w-[1400px] mx-auto" data-testid="companies-page">
      <div className="flex items-end justify-between mb-6">
        <div>
          <div className="label-cap">Auto-extracted</div>
          <h1 className="font-display text-3xl md:text-4xl mt-2">Companies</h1>
          <p className="text-sm text-[--text-secondary] mt-2">{rows.length} companies tracked across your mailbox.</p>
        </div>
        <button data-testid="export-csv-button" onClick={exportCsv} className="btn-primary inline-flex items-center gap-2">
          <Download size={14} /> Export CSV
        </button>
      </div>

      <div className="card-swiss !p-0">
        <div className="p-4 border-b border-[--border-color] relative max-w-md">
          <Search size={14} className="absolute left-7 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
          <input data-testid="companies-search-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search companies…" className="input-swiss pl-9" />
        </div>
        <div className="overflow-x-auto">
          <table className="table-swiss">
            <thead>
              <tr>
                <th>Company</th>
                <th>Domain</th>
                <th>Contacts</th>
                <th>Emails</th>
                <th>Last seen</th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr><td colSpan={5} className="text-center text-[--text-secondary] !py-8">No companies. Sync your mailbox first.</td></tr>
              ) : filtered.map(c => (
                <tr key={c.id} data-testid={`company-row-${c.domain}`}>
                  <td className="font-semibold">{c.company}</td>
                  <td className="font-mono text-xs text-[--text-secondary]">{c.domain}</td>
                  <td className="text-xs text-[--text-secondary]">{(c.contacts || []).slice(0, 3).map(x => x.name || x.email).join(", ")}{c.contacts?.length > 3 ? ` +${c.contacts.length - 3}` : ""}</td>
                  <td className="font-mono">{c.email_count}</td>
                  <td className="text-xs text-[--text-secondary]">{c.last_seen ? new Date(c.last_seen).toLocaleDateString() : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

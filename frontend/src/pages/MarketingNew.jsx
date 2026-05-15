import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { toast } from "sonner";
import { ChevronDown, ChevronRight, Search, Upload, ArrowRight, ArrowLeft, Loader2, AlertTriangle, Sparkles, X } from "lucide-react";

const STEPS = ["Audience", "Brief", "Generate"];

export default function MarketingNew() {
  const nav = useNavigate();
  const [step, setStep] = useState(0);
  const [companies, setCompanies] = useState([]);
  const [personal, setPersonal] = useState({ groups: [], total: 0 });
  const [audiences, setAudiences] = useState([]);
  const [expanded, setExpanded] = useState({});
  const [selected, setSelected] = useState({});  // email -> contact object
  const [q, setQ] = useState("");
  const [csvOpen, setCsvOpen] = useState(false);
  const [csvText, setCsvText] = useState("");
  const [csvName, setCsvName] = useState("Imported list");

  // Step 2 state
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [brief, setBrief] = useState("");
  const [tone, setTone] = useState("warm");
  const [languageMode, setLanguageMode] = useState("auto");
  const [useStyle, setUseStyle] = useState(true);
  const [excludeDays, setExcludeDays] = useState(14);
  const [saveAudienceAs, setSaveAudienceAs] = useState("");

  // Step 3
  const [creating, setCreating] = useState(false);
  const [preflight, setPreflight] = useState(null);

  useEffect(() => {
    Promise.all([api.get("/companies"), api.get("/audiences"), api.get("/personal-contacts")])
      .then(([cs, as, pc]) => { setCompanies(cs.data); setAudiences(as.data); setPersonal(pc.data); })
      .catch(() => toast.error("Failed to load contacts"));
  }, []);

  const selectedList = useMemo(() => Object.values(selected), [selected]);
  const selectedCount = selectedList.length;

  const toggleContact = (c, company, domain) => {
    setSelected(prev => {
      const k = c.email.toLowerCase();
      const next = { ...prev };
      if (next[k]) delete next[k];
      else next[k] = { email: k, name: c.name || "", company, domain };
      return next;
    });
  };

  const selectAllInCompany = (company) => {
    setSelected(prev => {
      const next = { ...prev };
      (company.contacts || []).forEach(c => {
        next[c.email.toLowerCase()] = {
          email: c.email.toLowerCase(),
          name: c.name || "",
          company: company.company,
          domain: company.domain,
        };
      });
      return next;
    });
  };
  const clearAllInCompany = (company) => {
    setSelected(prev => {
      const next = { ...prev };
      (company.contacts || []).forEach(c => delete next[c.email.toLowerCase()]);
      return next;
    });
  };

  const loadAudience = (aud) => {
    setSelected(prev => {
      const next = { ...prev };
      (aud.contacts || []).forEach(c => {
        next[c.email.toLowerCase()] = { ...c, email: c.email.toLowerCase() };
      });
      return next;
    });
    toast.success(`Loaded ${aud.contacts?.length || 0} contacts from "${aud.name}"`);
  };

  const importCsv = async () => {
    try {
      const { data } = await api.post("/audiences/import-csv", null, { params: { csv_text: csvText, audience_name: csvName } });
      toast.success(`Imported ${data.count} contacts as "${csvName}"`);
      setAudiences(prev => [data.audience, ...prev]);
      loadAudience(data.audience);
      setCsvOpen(false); setCsvText("");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Import failed");
    }
  };

  const filteredCompanies = useMemo(() => {
    if (!q.trim()) return companies;
    const ql = q.toLowerCase();
    return companies
      .map(c => ({
        ...c,
        contacts: (c.contacts || []).filter(x => (x.name + " " + x.email).toLowerCase().includes(ql)),
      }))
      .filter(c => c.company.toLowerCase().includes(ql) || c.contacts.length > 0);
  }, [companies, q]);

  const filteredAudiences = useMemo(() => {
    if (!q.trim()) return audiences;
    const ql = q.toLowerCase();
    return audiences
      .map(a => ({ ...a, contacts: (a.contacts || []).filter(x => ((x.name || "") + " " + (x.email || "")).toLowerCase().includes(ql)) }))
      .filter(a => (a.name || "").toLowerCase().includes(ql) || a.contacts.length > 0);
  }, [audiences, q]);

  const filteredPersonal = useMemo(() => {
    if (!q.trim()) return personal.groups || [];
    const ql = q.toLowerCase();
    return (personal.groups || [])
      .map(g => ({
        ...g,
        contacts: g.contacts.filter(x => (x.name + " " + x.email).toLowerCase().includes(ql)),
      }))
      .filter(g => g.contacts.length > 0);
  }, [personal, q]);

  const goNext = async () => {
    if (step === 0) {
      if (!selectedCount) return toast.error("Pick at least one contact");
      setStep(1); return;
    }
    if (step === 1) {
      if (!name.trim() || !subject.trim() || !brief.trim()) return toast.error("Fill name, subject, and brief");
      // preflight
      try {
        const { data } = await api.post("/campaigns/preflight", {
          name, subject, brief, tone, language_mode: languageMode,
          use_user_style: useStyle, exclude_recent_days: excludeDays,
          contacts: selectedList,
        });
        setPreflight(data);
        setStep(2);
      } catch (e) {
        toast.error(e.response?.data?.detail || "Preflight failed");
      }
    }
  };

  const createCampaign = async () => {
    setCreating(true);
    try {
      const { data } = await api.post("/campaigns", {
        name, subject, brief, tone, language_mode: languageMode,
        use_user_style: useStyle, exclude_recent_days: excludeDays,
        contacts: selectedList,
        save_audience_as: saveAudienceAs.trim() || null,
      }, { timeout: 600000 });
      toast.success(`Campaign created with ${data.drafts.length} drafts`);
      nav(`/marketing/${data.campaign.id}`);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to create");
    } finally { setCreating(false); }
  };

  return (
    <div className="p-8 max-w-[1400px] mx-auto" data-testid="marketing-new-page">
      <div className="label-cap">New campaign</div>
      <h1 className="font-display text-3xl md:text-4xl mt-2 mb-2">{STEPS[step]}</h1>
      <p className="text-sm text-[--text-secondary] mb-6">Step {step + 1} of {STEPS.length}</p>

      <div className="flex gap-1 mb-8">
        {STEPS.map((s, i) => (
          <div key={i} className={`flex-1 h-1 ${i <= step ? 'bg-[--accent-primary]' : 'bg-[--bg-tertiary]'}`} />
        ))}
      </div>

      {step === 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6" data-testid="step-audience">
          <div className="lg:col-span-2 space-y-4">
            <div className="flex gap-3 flex-wrap">
              <div className="relative flex-1 min-w-[200px]">
                <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[--text-tertiary]" />
                <input data-testid="audience-search" value={q} onChange={e => setQ(e.target.value)} placeholder="Search contacts or companies…" className="input-swiss pl-9" />
              </div>
              <button onClick={() => setCsvOpen(true)} className="btn-secondary inline-flex items-center gap-2" data-testid="import-csv-button">
                <Upload size={14} /> Import CSV
              </button>
            </div>

            {audiences.length > 0 && (
              <div className="card-swiss !p-0">
                <div className="px-5 py-3 border-b border-[--border-color] flex items-center justify-between bg-[--bg-secondary]">
                  <div className="label-cap">Saved audiences & imports</div>
                  <span className="text-xs text-[--text-tertiary]">{audiences.length}</span>
                </div>
                {filteredAudiences.length === 0 ? (
                  <div className="px-5 py-3 text-xs text-[--text-secondary]">No matches.</div>
                ) : filteredAudiences.map(a => {
                  const aid = `aud-${a.id}`;
                  const open = !!expanded[aid];
                  const selCount = (a.contacts || []).filter(x => selected[x.email.toLowerCase()]).length;
                  return (
                    <div key={a.id} className="border-b border-[--border-color] last:border-0" data-testid={`audience-row-${a.id}`}>
                      <div className="flex items-center gap-2 px-5 py-3 hover:bg-[--bg-secondary]">
                        <button onClick={() => setExpanded(p => ({ ...p, [aid]: !p[aid] }))} className="flex items-center gap-3 min-w-0 flex-1 text-left">
                          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                          <div className="min-w-0">
                            <div className="text-sm font-semibold truncate flex items-center gap-2">
                              {a.name}
                              {a.imported && <span className="pill !py-0 text-[10px]">IMPORTED</span>}
                            </div>
                            <div className="text-xs text-[--text-tertiary] truncate">{a.contacts?.length || 0} contacts</div>
                          </div>
                        </button>
                        {selCount > 0 && <span className="pill pill-blue !py-0 shrink-0">{selCount} selected</span>}
                        <button onClick={async (e) => { e.stopPropagation(); if (!window.confirm(`Delete audience "${a.name}"?`)) return; await api.delete(`/audiences/${a.id}`); setAudiences(prev => prev.filter(x => x.id !== a.id)); toast.success("Deleted"); }} className="p-1.5 text-[--text-tertiary] hover:text-[--accent-alert]" title="Delete audience" data-testid={`delete-audience-${a.id}`}>
                          <X size={12} />
                        </button>
                      </div>
                      {open && (
                        <div className="border-t border-[--border-color] bg-[--bg-secondary]">
                          <div className="flex gap-3 px-5 py-2 text-xs">
                            <button onClick={() => selectAllInCompany({ contacts: a.contacts, company: a.name, domain: a.name })} className="text-[--accent-primary] hover:underline">Select all</button>
                            <button onClick={() => clearAllInCompany({ contacts: a.contacts })} className="text-[--text-secondary] hover:underline">Clear</button>
                          </div>
                          {(a.contacts || []).map(x => {
                            const k = (x.email || "").toLowerCase();
                            const isSel = !!selected[k];
                            return (
                              <label key={k} className="flex items-center gap-3 px-5 py-2 hover:bg-[--bg-primary] cursor-pointer text-sm" data-testid={`audience-contact-${k}`}>
                                <input type="checkbox" checked={isSel} onChange={() => toggleContact(x, x.company || a.name, x.domain || "")} />
                                <span className="font-medium">{x.name || "(no name)"}</span>
                                <span className="text-[--text-tertiary] font-mono text-xs">{x.email}</span>
                              </label>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            <div className="card-swiss !p-0">
              {filteredPersonal.length > 0 && (
                <div className="border-b-2 border-[--accent-primary] bg-[--bg-secondary]" data-testid="personal-contacts-group">
                  {filteredPersonal.map(g => {
                    const gid = `personal-${g.domain}`;
                    const open = !!expanded[gid];
                    const selCount = (g.contacts || []).filter(x => selected[x.email.toLowerCase()]).length;
                    return (
                      <div key={gid} className="border-b border-[--border-color] last:border-0">
                        <button onClick={() => setExpanded(p => ({ ...p, [gid]: !p[gid] }))} className="w-full flex items-center justify-between gap-3 px-5 py-3 hover:bg-white">
                          <div className="flex items-center gap-3 min-w-0">
                            {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                            <div className="text-left min-w-0">
                              <div className="text-sm font-semibold truncate flex items-center gap-2">
                                Personal · {g.domain}
                                <span className="pill !py-0 text-[10px]">PERSONAL</span>
                              </div>
                              <div className="text-xs text-[--text-tertiary] font-mono truncate">{g.contacts.length} contacts</div>
                            </div>
                          </div>
                          {selCount > 0 && <span className="pill pill-blue !py-0 shrink-0">{selCount} selected</span>}
                        </button>
                        {open && (
                          <div className="border-t border-[--border-color] bg-white">
                            <div className="flex gap-3 px-5 py-2 text-xs">
                              <button onClick={() => selectAllInCompany({ contacts: g.contacts, company: `Personal (${g.domain})`, domain: g.domain })} className="text-[--accent-primary] hover:underline">Select all</button>
                              <button onClick={() => clearAllInCompany({ contacts: g.contacts })} className="text-[--text-secondary] hover:underline">Clear</button>
                            </div>
                            {g.contacts.map(x => {
                              const k = x.email.toLowerCase();
                              const isSel = !!selected[k];
                              return (
                                <label key={k} className="flex items-center gap-3 px-5 py-2 hover:bg-[--bg-secondary] cursor-pointer text-sm" data-testid={`personal-contact-${k}`}>
                                  <input type="checkbox" checked={isSel} onChange={() => toggleContact(x, `Personal (${g.domain})`, g.domain)} />
                                  <span className="font-medium">{x.name || "(no name)"}</span>
                                  <span className="text-[--text-tertiary] font-mono text-xs">{x.email}</span>
                                  <span className="ml-auto text-[10px] text-[--text-tertiary]">{x.count} msgs</span>
                                </label>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
              {filteredCompanies.length === 0 && filteredPersonal.length === 0 ? (
                <div className="p-8 text-sm text-[--text-secondary] text-center">No companies. Sync your mailbox first or import a CSV.</div>
              ) : filteredCompanies.map(c => {
                const open = !!expanded[c.id];
                const selCount = (c.contacts || []).filter(x => selected[x.email.toLowerCase()]).length;
                return (
                  <div key={c.id} className="border-b border-[--border-color] last:border-0" data-testid={`company-${c.id}`}>
                    <button onClick={() => setExpanded(p => ({ ...p, [c.id]: !p[c.id] }))} className="w-full flex items-center justify-between gap-3 px-5 py-3 hover:bg-[--bg-secondary]">
                      <div className="flex items-center gap-3 min-w-0">
                        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        <div className="text-left min-w-0">
                          <div className="text-sm font-semibold truncate">{c.company}</div>
                          <div className="text-xs text-[--text-tertiary] font-mono truncate">{c.domain} · {c.contacts?.length || 0} contacts</div>
                        </div>
                      </div>
                      {selCount > 0 && <span className="pill pill-blue !py-0 shrink-0">{selCount} selected</span>}
                    </button>
                    {open && (
                      <div className="border-t border-[--border-color] bg-[--bg-secondary]">
                        <div className="flex gap-3 px-5 py-2 text-xs">
                          <button onClick={() => selectAllInCompany(c)} className="text-[--accent-primary] hover:underline" data-testid={`select-all-${c.id}`}>Select all</button>
                          <button onClick={() => clearAllInCompany(c)} className="text-[--text-secondary] hover:underline">Clear</button>
                        </div>
                        {(c.contacts || []).map(x => {
                          const k = x.email.toLowerCase();
                          const isSel = !!selected[k];
                          return (
                            <label key={k} className="flex items-center gap-3 px-5 py-2 hover:bg-white cursor-pointer text-sm" data-testid={`contact-${k}`}>
                              <input type="checkbox" checked={isSel} onChange={() => toggleContact(x, c.company, c.domain)} />
                              <span className="font-medium">{x.name || "(no name)"}</span>
                              <span className="text-[--text-tertiary] font-mono text-xs">{x.email}</span>
                            </label>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          <div className="card-swiss h-fit sticky top-6" data-testid="selection-summary">
            <div className="label-cap mb-2">Selection</div>
            <div className="font-display text-3xl">{selectedCount}</div>
            <div className="text-xs text-[--text-secondary] mt-1 mb-4">contacts picked</div>
            {selectedCount > 0 && (
              <div className="max-h-64 overflow-y-auto border-t border-[--border-color] pt-3 space-y-1.5">
                {selectedList.slice(0, 50).map(c => (
                  <div key={c.email} className="flex items-center justify-between gap-2 text-xs">
                    <span className="truncate">{c.name || c.email}</span>
                    <button onClick={() => setSelected(p => { const n = { ...p }; delete n[c.email]; return n; })} className="shrink-0 text-[--text-tertiary] hover:text-[--accent-alert]">
                      <X size={12} />
                    </button>
                  </div>
                ))}
                {selectedList.length > 50 && <div className="text-xs text-[--text-tertiary]">+ {selectedList.length - 50} more</div>}
              </div>
            )}
            <button onClick={goNext} disabled={!selectedCount} className="btn-primary w-full mt-5 inline-flex items-center justify-center gap-2" data-testid="step1-next-button">
              Next <ArrowRight size={14} />
            </button>
          </div>
        </div>
      )}

      {step === 1 && (
        <div className="max-w-3xl space-y-5" data-testid="step-brief">
          <div>
            <label className="label-cap block mb-2">Campaign name (internal)</label>
            <input data-testid="campaign-name-input" value={name} onChange={e => setName(e.target.value)} className="input-swiss" placeholder="e.g. October bulk-order outreach" />
          </div>
          <div>
            <label className="label-cap block mb-2">Subject line</label>
            <input data-testid="campaign-subject-input" value={subject} onChange={e => setSubject(e.target.value)} className="input-swiss" placeholder="e.g. 40% off bulk orders this October" />
          </div>
          <div>
            <label className="label-cap block mb-2">Brief — instructions for the AI</label>
            <textarea data-testid="campaign-brief-textarea" value={brief} onChange={e => setBrief(e.target.value)} rows={8} className="input-swiss font-mono text-sm" placeholder='e.g. "Greet them as {{first_name}}. Mention {{company}} by name. Pitch our 40% bulk discount, mention Mumbai warehouse, end with a CTA to book a 15-min call."' />
            <div className="text-xs text-[--text-tertiary] mt-2">
              Placeholders: <code className="font-mono">{"{{first_name}}"}</code>, <code className="font-mono">{"{{name}}"}</code>, <code className="font-mono">{"{{company}}"}</code>, <code className="font-mono">{"{{email}}"}</code> — these get filled per recipient.
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="label-cap block mb-2">Tone</label>
              <select data-testid="tone-select" value={tone} onChange={e => setTone(e.target.value)} className="input-swiss">
                <option value="warm">Warm</option>
                <option value="formal">Formal</option>
                <option value="direct">Direct</option>
                <option value="quirky">Quirky</option>
              </select>
            </div>
            <div>
              <label className="label-cap block mb-2">Language</label>
              <select data-testid="lang-select" value={languageMode} onChange={e => setLanguageMode(e.target.value)} className="input-swiss">
                <option value="auto">Auto-detect per contact</option>
                <option value="en">Force English</option>
                <option value="ru">Force Russian</option>
              </select>
            </div>
            <div>
              <label className="label-cap block mb-2">Skip if emailed within</label>
              <select data-testid="recency-select" value={excludeDays} onChange={e => setExcludeDays(parseInt(e.target.value))} className="input-swiss">
                <option value={0}>Don't skip</option>
                <option value={7}>Last 7 days</option>
                <option value={14}>Last 14 days</option>
                <option value={30}>Last 30 days</option>
              </select>
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm cursor-pointer">
            <input type="checkbox" checked={useStyle} onChange={e => setUseStyle(e.target.checked)} data-testid="use-style-checkbox" />
            <span>Use my learned writing style</span>
          </label>
          <div>
            <label className="label-cap block mb-2">Save this selection as audience (optional)</label>
            <input data-testid="save-audience-input" value={saveAudienceAs} onChange={e => setSaveAudienceAs(e.target.value)} className="input-swiss" placeholder="e.g. Q4 prospects" />
          </div>
          <div className="flex justify-between pt-4">
            <button onClick={() => setStep(0)} className="btn-secondary inline-flex items-center gap-2" data-testid="step2-back-button"><ArrowLeft size={14} /> Back</button>
            <button onClick={goNext} className="btn-primary inline-flex items-center gap-2" data-testid="step2-next-button">Continue <ArrowRight size={14} /></button>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="max-w-3xl space-y-5" data-testid="step-generate">
          <div className="card-swiss">
            <div className="label-cap mb-2">Ready to generate</div>
            <div className="text-sm space-y-2">
              <div className="flex justify-between"><span>Total contacts picked</span><span className="font-mono font-bold">{preflight?.total ?? selectedCount}</span></div>
              <div className="flex justify-between"><span>Recently emailed (will be skipped)</span><span className="font-mono">{preflight?.recently_contacted?.length ?? 0}</span></div>
              <div className="flex justify-between border-t border-[--border-color] pt-2"><span className="font-bold">Drafts that will be generated</span><span className="font-mono font-bold text-[--accent-primary]">{preflight?.ok_to_send?.length ?? selectedCount}</span></div>
            </div>
            {preflight?.daily_limit_warning && (
              <div className="mt-4 border border-[--accent-alert] bg-red-50 p-3 text-xs flex items-start gap-2">
                <AlertTriangle size={14} className="text-[--accent-alert] shrink-0 mt-0.5" />
                <span>Yandex throttles around 150–500 sends/day. Consider splitting this campaign across multiple days.</span>
              </div>
            )}
            {preflight?.recently_contacted?.length > 0 && (
              <details className="mt-3 text-xs">
                <summary className="cursor-pointer text-[--text-secondary]">Show recently-contacted ({preflight.recently_contacted.length})</summary>
                <ul className="mt-2 space-y-1 font-mono text-[--text-tertiary]">
                  {preflight.recently_contacted.slice(0, 20).map((r, i) => <li key={i}>{r.email} — {r.last_contacted?.slice(0,10)}</li>)}
                </ul>
              </details>
            )}
          </div>
          <p className="text-xs text-[--text-secondary]">
            Each draft is generated separately, personalized with the contact's name and history. This may take a minute per ~3 contacts. You can edit/regenerate each draft after creation, then push all to Yandex Drafts with one click.
          </p>
          <div className="flex justify-between pt-4">
            <button onClick={() => setStep(1)} disabled={creating} className="btn-secondary inline-flex items-center gap-2"><ArrowLeft size={14} /> Back</button>
            <button onClick={createCampaign} disabled={creating} className="btn-primary inline-flex items-center gap-2" data-testid="generate-campaign-button">
              {creating ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />} {creating ? "Generating drafts…" : "Generate drafts"}
            </button>
          </div>
        </div>
      )}

      {csvOpen && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm z-50 flex items-center justify-center p-6" data-testid="csv-modal">
          <div className="bg-white border border-[--border-color] w-full max-w-2xl">
            <div className="flex justify-between items-center px-6 py-4 border-b border-[--border-color]">
              <h3 className="font-display text-lg">Import contacts from CSV</h3>
              <button onClick={() => setCsvOpen(false)}><X size={16} /></button>
            </div>
            <div className="p-6 space-y-4">
              <p className="text-sm text-[--text-secondary]">Paste CSV text with columns <code>email,name,company</code> (only <code>email</code> is required).</p>
              <input value={csvName} onChange={e => setCsvName(e.target.value)} placeholder="Audience name" className="input-swiss" data-testid="csv-name-input" />
              <textarea data-testid="csv-text-input" value={csvText} onChange={e => setCsvText(e.target.value)} rows={10} className="input-swiss font-mono text-xs" placeholder={"email,name,company\njohn@example.com,John Doe,Example Inc\njane@acme.com,Jane,Acme"} />
            </div>
            <div className="flex gap-3 px-6 py-4 border-t border-[--border-color]">
              <button onClick={() => setCsvOpen(false)} className="btn-secondary flex-1">Cancel</button>
              <button onClick={importCsv} disabled={!csvText.trim()} className="btn-primary flex-1" data-testid="csv-import-confirm">Import</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

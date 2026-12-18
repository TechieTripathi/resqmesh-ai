import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import { SEVERITIES, SEV_LABEL, STATUS_LABEL, ago, label } from "./util.js";
import { SevBadge, Conf, ModeTag, sevColor } from "./components/common.jsx";
import IncidentMap from "./components/IncidentMap.jsx";
import IncidentDrawer from "./components/IncidentDrawer.jsx";
import { IntakePanel, DuplicatesPanel, ResourcesPanel, SitrepPanel, AuditPanel } from "./components/Panels.jsx";

const DEFAULT_CENTER = { lat: 25.605, lng: 85.13, zoom: 12 };

function Logo() {
  return (
    <svg width="34" height="34" viewBox="0 0 32 32" aria-hidden>
      <path d="M16 3l11 6.3v13.4L16 29 5 22.7V9.3z" fill="none" stroke="#22D3EE" strokeWidth="1.6" />
      <path d="M16 3v10M27 9.3l-8 4.6M27 22.7l-8-4.6M16 29V19M5 22.7l8-4.6M5 9.3l8 4.6" stroke="#22D3EE" strokeWidth="1" opacity=".55" />
      <circle cx="16" cy="16" r="3.4" fill="#EF4444" />
    </svg>
  );
}

function Clock() {
  const [t, setT] = useState(new Date());
  useEffect(() => { const i = setInterval(() => setT(new Date()), 1000); return () => clearInterval(i); }, []);
  return <span className="clock">{t.toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata" })} IST</span>;
}

export default function App() {
  const [health, setHealth] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [stats, setStats] = useState(null);
  const [incidents, setIncidents] = useState([]);
  const [groups, setGroups] = useState([]);
  const [resources, setResources] = useState([]);
  const [audit, setAudit] = useState([]);
  const [sel, setSel] = useState(null);
  const [tab, setTab] = useState("intake");
  const [filter, setFilter] = useState("all");
  const [toastMsg, setToastMsg] = useState(null);

  const toast = useCallback((msg, err = false) => {
    setToastMsg({ msg, err });
    setTimeout(() => setToastMsg(null), 3500);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [h, s, inc, g, r, a] = await Promise.all([api.health(), api.stats(), api.incidents(), api.duplicates(), api.resources(), api.audit()]);
      setHealth(h); setStats(s); setIncidents(inc); setGroups(g); setResources(r); setAudit(a.filter((x) => x.actor !== "system"));
    } catch (e) { toast(`API unreachable: ${e.message}`, true); }
  }, [toast]);

  useEffect(() => { api.config().then(setCfg).catch(() => {}); refresh(); }, [refresh]);
  const jobRunning = health?.job?.running;
  useEffect(() => {
    const i = setInterval(refresh, jobRunning ? 2000 : 10000);
    return () => clearInterval(i);
  }, [refresh, jobRunning]);

  const ai = health?.ai;
  const aiOn = !!ai?.configured;

  async function runGemini() {
    try { await api.reanalyze(true); toast("Gemini re-analysis started for all reports"); refresh(); }
    catch (e) { toast(e.message, true); }
  }
  async function reset() {
    if (!confirm("Reset demo? This deletes uploaded reports and reloads the simulated dataset.")) return;
    try { await api.reset(); setSel(null); toast("Demo data reset"); refresh(); } catch (e) { toast(e.message, true); }
  }

  const shown = incidents.filter((i) =>
    filter === "all" ? true : filter === "open" ? !["resolved", "false_report"].includes(i.status) : i.effective_severity === filter);
  const total = stats ? SEVERITIES.reduce((n, s) => n + stats.by_severity[s], 0) || 1 : 1;

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <Logo />
          <div>
            <h1>RESQMESH <span>AI</span></h1>
            <small>Turning fragmented emergency information into coordinated disaster response intelligence</small>
          </div>
        </div>
        <span className="spacer" />
        {health?.data_label && <span className="sim-chip">{health.data_label.toUpperCase()}</span>}
        <span className="mode-pill" title={ai?.last_error || ""}>
          <span className={`dot ${ai?.mode === "gemini" ? "live" : ai?.mode === "degraded" ? "warn" : "off"}`} />
          {ai ? (ai.mode === "gemini" ? `Gemini · ${ai.model}` : ai.mode === "degraded" ? `Gemini degraded · fallback active` : "AI offline · rule-based fallback") : "connecting…"}
        </span>
        <Clock />
        <button className="btn primary" onClick={runGemini} disabled={!aiOn || jobRunning} title={aiOn ? "Re-run all reports through Gemini agents" : "Set GEMINI_API_KEY on the server"}>
          {jobRunning ? `Analysing ${health.job.done}/${health.job.total}…` : "Run Gemini on all reports"}
        </button>
        <button className="btn danger" onClick={reset}>Reset demo</button>
      </header>

      <div className="banner">
        <b>Decision support only.</b> AI severity and resource suggestions are recommendations; an operator verifies every incident and approves every deployment. Nothing is dispatched automatically.
      </div>
      {ai && !aiOn && (
        <div className="banner warn">GEMINI_API_KEY is not set: agents are running in rule-based fallback mode (keyword extraction, no image/audio understanding). Set the key and press "Run Gemini on all reports".</div>
      )}

      <main>
        {stats && (
          <section className="kpis">
            <div className="kpi"><div className="v">{stats.reports}</div><div className="l">Reports received</div><div className="s">{stats.simulated} simulated · {stats.real} real</div></div>
            <div className="kpi"><div className="v">{stats.unique_incidents}</div><div className="l">Unique incidents</div><div className="s">{stats.open_incidents} open</div></div>
            {SEVERITIES.map((s) => (
              <div key={s} className="kpi sev" style={{ "--c": sevColor(s) }}><div className="v">{stats.by_severity[s]}</div><div className="l">{SEV_LABEL[s]}</div><div className="s">open incidents</div></div>
            ))}
            <div className="kpi"><div className="v" style={{ color: "#c4b5fd" }}>{stats.duplicate_groups}</div><div className="l">Duplicate groups</div><div className="s">{stats.duplicates_merged} reports merged</div></div>
            <div className="kpi"><div className="v" style={{ color: "var(--ai)" }}>{stats.awaiting_review}</div><div className="l">Awaiting review</div><div className="s">{stats.overrides} AI overrides</div></div>
            <div className="kpi"><div className="v" style={{ color: "var(--sim)" }}>{stats.unverified_locations}</div><div className="l">Unverified location</div><div className="s">not pinned on map</div></div>
          </section>
        )}
        {stats && (
          <div className="sevbar" title="Open incidents by severity">
            {SEVERITIES.map((s) => <div key={s} style={{ width: `${(stats.by_severity[s] / total) * 100}%`, background: sevColor(s) }} />)}
          </div>
        )}

        <div className="grid-main">
          <section className="card">
            <div className="card-h"><h2>Incident map</h2><span className="muted" style={{ fontSize: 12 }}>{cfg?.map_center?.label}</span></div>
            <IncidentMap incidents={incidents} center={cfg?.map_center || DEFAULT_CENTER} onSelect={setSel} />
          </section>

          <section className="card">
            <div className="card-h" style={{ flexWrap: "wrap" }}>
              <h2>Priority queue</h2>
              <span className="spacer" />
              <div className="filters">
                {["all", "open", ...SEVERITIES].map((f) => (
                  <button key={f} className={`chip ${filter === f ? "on" : ""}`} style={SEVERITIES.includes(f) ? { "--c": sevColor(f) } : {}} onClick={() => setFilter(f)}>
                    {SEV_LABEL[f] || f}
                  </button>
                ))}
              </div>
            </div>
            <div className="queue">
              {shown.map((i) => {
                const ex = i.extraction || {};
                return (
                  <div key={i.id} className={`qi ${sel === i.id ? "sel" : ""} ${["resolved", "false_report"].includes(i.status) ? "done" : ""}`}
                    style={{ "--c": sevColor(i.effective_severity) }} onClick={() => setSel(i.id)}>
                    <span className="stripe" />
                    <div>
                      <div className="row1">
                        <SevBadge s={i.effective_severity} />
                        <span className="id">{i.id}</span>
                        {i.is_simulated && <span className="tag sim">SIM</span>}
                        <ModeTag mode={i.ai_mode} />
                        {i.duplicate_group && <span className="tag grp">{i.duplicate_group}</span>}
                        {i.operator_severity && <span className="tag ovr">OVERRIDE</span>}
                        <span className="spacer" />
                        <span className="muted" style={{ fontSize: 11.5 }}>{ago(i.submitted_at)}</span>
                      </div>
                      <div className="sum">{i.summary}</div>
                      <div className="meta">
                        <span>📍 {i.location_match || <span style={{ color: "var(--sim)" }}>unverified</span>}</span>
                        <span>👥 {ex.people_affected ?? "?"}</span>
                        {(ex.vulnerable_groups || []).length > 0 && <span>⚠ {ex.vulnerable_groups.map(label).join(", ")}</span>}
                        <span>{STATUS_LABEL[i.status]}</span>
                        <Conf v={i.confidence} />
                      </div>
                    </div>
                  </div>
                );
              })}
              {!shown.length && <div className="empty">No incidents.</div>}
            </div>
          </section>
        </div>

        <section className="card">
          <div className="tabs">
            {[
              ["intake", "New report intake"],
              ["dups", "Duplicate groups", groups.length],
              ["res", "Rescue resources", resources.filter((r) => r.shortfall).length ? "!" : null],
              ["sitrep", "Situation report · EN / हिंदी"],
              ["audit", "Operator audit", audit.length],
            ].map(([k, t, n]) => (
              <button key={k} className={`tab ${tab === k ? "on" : ""}`} onClick={() => setTab(k)}>{t}{n != null && n !== 0 && <span className="n">{n}</span>}</button>
            ))}
          </div>
          <div className="card-b">
            {tab === "intake" && <IntakePanel onCreated={refresh} onOpen={setSel} toast={toast} aiOn={aiOn} />}
            {tab === "dups" && <DuplicatesPanel groups={groups} onOpen={setSel} />}
            {tab === "res" && <ResourcesPanel resources={resources} />}
            {tab === "sitrep" && <SitrepPanel toast={toast} aiOn={aiOn} />}
            {tab === "audit" && <AuditPanel rows={audit} onOpen={setSel} />}
          </div>
        </section>
        <p className="muted" style={{ fontSize: 11.5, textAlign: "center" }}>
          RESQMESH AI · Open Innovation / AI for India · Map data © OpenStreetMap contributors · Locality coordinates are approximate.
        </p>
      </main>

      {sel && <IncidentDrawer id={sel} onClose={() => setSel(null)} onChanged={refresh} toast={toast} />}
      {toastMsg && <div className={`toast ${toastMsg.err ? "err" : ""}`}>{toastMsg.msg}</div>}
    </>
  );
}

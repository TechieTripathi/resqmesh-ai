import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { STATUS_LABEL, SEV_LABEL, SEVERITIES, fmtDateTime, label, ago } from "../util.js";
import { SevBadge, Conf, ModeTag, LocTag, sevColor } from "./common.jsx";

export default function IncidentDrawer({ id, onClose, onChanged, toast }) {
  const [inc, setInc] = useState(null);
  const [form, setForm] = useState({ severity: "", status: "", reason: "" });
  const [busy, setBusy] = useState(false);

  const load = () => api.incident(id).then((d) => { setInc(d); setForm({ severity: "", status: "", reason: "" }); }).catch((e) => toast(e.message, true));
  useEffect(() => { load(); }, [id]);
  useEffect(() => {
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  if (!inc) return (<><div className="overlay" onClick={onClose} /><aside className="drawer"><div className="empty">Loading…</div></aside></>);

  const ex = inc.extraction || {};
  const dup = inc.duplicate_evidence || {};
  const maxPts = Math.max(25, ...(inc.severity_factors || []).map((f) => f.points));

  async function submit(extra = {}) {
    if (form.reason.trim().length < 3) return toast("Enter a reason (logged in the audit trail).", true);
    const body = { reason: form.reason.trim(), operator: "operator", ...extra };
    if (form.severity) body.severity = form.severity;
    if (form.status) body.status = form.status;
    setBusy(true);
    try {
      const d = await api.override(id, body);
      setInc(d); setForm({ severity: "", status: "", reason: "" });
      toast("Operator decision recorded");
      onChanged();
    } catch (e) { toast(e.message, true); } finally { setBusy(false); }
  }

  async function reanalyze() {
    setBusy(true);
    try { setInc(await api.reanalyzeOne(id, true)); toast("Re-analysed"); onChanged(); }
    catch (e) { toast(e.message, true); } finally { setBusy(false); }
  }

  const mime = inc.media_mime || "";
  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label={`Incident ${inc.id}`}>
        <div className="drawer-h">
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <SevBadge s={inc.effective_severity} />
            <b className="mono">{inc.id}</b>
            {inc.is_simulated ? <span className="tag sim">SIMULATED</span> : <span className="tag">REAL REPORT</span>}
            <ModeTag mode={inc.ai_mode} />
            <LocTag src={inc.location_source} />
            {inc.operator_severity && <span className="tag ovr">OVERRIDDEN (AI: {SEV_LABEL[inc.severity]})</span>}
            <span className="spacer" />
            <button className="btn sm ghost" onClick={onClose}>Close ✕</button>
          </div>
          <div className="muted" style={{ marginTop: 6, fontSize: 12 }}>
            {STATUS_LABEL[inc.status]} · score {inc.severity_score}/100 · confidence <Conf v={inc.confidence} />
          </div>
        </div>

        <section>
          <h3>Original report (preserved as received)</h3>
          {inc.raw_text && <div className="quote">{inc.raw_text}</div>}
          {inc.media_url && (
            <div className="media-prev" style={{ marginTop: 10 }}>
              {mime.startsWith("image/") && <img src={inc.media_url} alt="Reporter's evidence" />}
              {mime.startsWith("video/") && <video src={inc.media_url} controls />}
              {mime.startsWith("audio/") && <audio src={inc.media_url} controls />}
              <div className="muted" style={{ fontSize: 11.5 }}>{inc.media_name} · {mime}</div>
            </div>
          )}
          <dl className="kv" style={{ marginTop: 10 }}>
            <dt>Source / modality</dt><dd>{inc.source} · {inc.modality}{inc.source === "voice_note" && !inc.media_url ? " (simulated transcript)" : ""}</dd>
            <dt>Submitted</dt><dd>{fmtDateTime(inc.submitted_at)} ({ago(inc.submitted_at)})</dd>
            <dt>Received by system</dt><dd>{fmtDateTime(inc.received_at)}</dd>
            {inc.reporter_lat != null && <><dt>Reporter GPS</dt><dd className="mono">{inc.reporter_lat.toFixed(5)}, {inc.reporter_lng.toFixed(5)}</dd></>}
          </dl>
        </section>

        <section>
          <h3>AI summary</h3>
          <p style={{ margin: "0 0 6px" }}>{inc.summary}</p>
          {inc.summary_hi && <p style={{ margin: 0, color: "#cbd5e1" }} lang="hi">{inc.summary_hi}</p>}
          {ex.transcript && <><h3 style={{ marginTop: 12 }}>Transcript</h3><div className="quote" style={{ borderLeftColor: "var(--ai)" }}>{ex.transcript}</div></>}
          {ex.translation_en && <p className="muted"><b>Translation:</b> {ex.translation_en}</p>}
        </section>

        <section>
          <h3>Extracted facts</h3>
          <dl className="kv">
            <dt>Location (as stated)</dt><dd>{ex.location_text || <span className="muted">not stated</span>}{inc.location_match && <span className="muted"> → {inc.location_match}</span>}</dd>
            <dt>People affected</dt><dd>{ex.people_affected ?? <span className="muted">unknown (not stated)</span>} {ex.people_affected != null && <span className="muted">({ex.people_count_basis})</span>}</dd>
            <dt>Water level</dt><dd>{ex.water_level}</dd>
            <dt>Language</dt><dd>{ex.language}</dd>
            <dt>Hazards</dt><dd className="pills">{(ex.hazards || []).map((h) => <span key={h} className="tag">{label(h)}</span>)}</dd>
            <dt>Vulnerable</dt><dd className="pills">{(ex.vulnerable_groups || []).map((h) => <span key={h} className="tag warn">{label(h)}</span>)}</dd>
            <dt>Needs</dt><dd className="pills">{(ex.needs || []).map((h) => <span key={h} className="tag ai">{label(h)}</span>)}</dd>
            <dt>Agents</dt><dd>{(ex.source_agents || []).join(", ")}</dd>
          </dl>
          {ex.evidence?.length > 0 && <><h3 style={{ marginTop: 12 }}>Supporting evidence</h3><ul className="list">{ex.evidence.map((e, i) => <li key={i}>{e}</li>)}</ul></>}
          {ex.uncertainties?.length > 0 && <><h3 style={{ marginTop: 12, color: "var(--sim)" }}>Uncertainty</h3><ul className="list">{ex.uncertainties.map((e, i) => <li key={i}>{e}</li>)}</ul></>}
        </section>

        <section>
          <h3>Why this priority</h3>
          <p style={{ marginTop: 0, fontSize: 13 }}>{inc.reasoning}</p>
          {(inc.severity_factors || []).map((f, i) => (
            <div key={i} className="factor" style={{ "--c": sevColor(inc.severity) }} title={f.detail}>
              <span>{f.factor}{f.detail && f.detail.length < 50 && <span className="muted"> · {f.detail}</span>}</span>
              <span className="bar"><b style={{ width: `${(f.points / maxPts) * 100}%` }} /></span>
              <span className="pts">+{f.points}</span>
            </div>
          ))}
          <p className="muted" style={{ fontSize: 11.5 }}>Thresholds: Critical ≥ 60 · High ≥ 40 · Medium ≥ 20 · Low &lt; 20. Rules score facts the agents extracted.</p>
        </section>

        <section>
          <h3>Recommended resources <span className="tag warn" style={{ marginLeft: 6 }}>RECOMMENDATION · NOT DISPATCHED</span></h3>
          {(inc.recommended_resources || []).length === 0 && <p className="muted">No field resource recommended.</p>}
          {(inc.recommended_resources || []).map((r) => (
            <div key={r.type} className="factor" style={{ gridTemplateColumns: "1fr auto" }}>
              <span><b>{r.quantity} × {label(r.type)}</b> <span className="muted">· {r.reason}</span></span>
              {inc.approved_resources?.some((a) => a.type === r.type) && <span className="tag" style={{ color: "var(--ok)" }}>APPROVED</span>}
            </div>
          ))}
          <ul className="list" style={{ marginTop: 8 }}>{(inc.recommended_actions || []).map((a, i) => <li key={i}>{a}</li>)}</ul>
        </section>

        {inc.duplicate_group && (
          <section>
            <h3>Duplicate group {inc.duplicate_group} <span className="tag grp">{inc.group_members?.length} reports</span></h3>
            {inc.duplicate_of && dup.best && (
              <p className="muted" style={{ fontSize: 12 }}>
                Matched {dup.best.matched_incident}: score {dup.best.score} (threshold {dup.threshold}) · {dup.best.method}
                {dup.best.distance_km != null && ` · ${dup.best.distance_km} km`} · {dup.best.time_gap_h} h apart
              </p>
            )}
            {(inc.group_members || []).map((m) => (
              <div key={m.id} style={{ fontSize: 12.5, padding: "4px 0" }}>
                <span className="mono">{m.id}</span> <span className="tag">{m.source}</span> {m.id === inc.id && <b>(this)</b>} {m.summary?.slice(0, 90)}
              </div>
            ))}
          </section>
        )}

        <section>
          <h3>Agent trace</h3>
          <div className="trace">
            {(inc.trace || []).map((t, i) => (
              <div key={i} className="tr" style={{ "--c": t.mode === "gemini" ? "var(--ai)" : t.mode === "fallback" ? "var(--sim)" : "var(--muted)" }}>
                <span className="d" />
                <span><b>{t.agent}</b> <span className="muted">· {t.mode}</span>{t.note && <small>{t.note}</small>}</span>
                <span className="mono muted">{t.ms} ms</span>
              </div>
            ))}
          </div>
        </section>

        <section>
          <h3>Operator decision (human in the loop)</h3>
          <div className="ops">
            <div className="row">
              <div className="field"><label>Severity</label>
                <select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>
                  <option value="">Keep ({SEV_LABEL[inc.effective_severity]})</option>
                  {SEVERITIES.map((s) => <option key={s} value={s}>{SEV_LABEL[s]}</option>)}
                </select></div>
              <div className="field"><label>Status</label>
                <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
                  <option value="">Keep ({STATUS_LABEL[inc.status]})</option>
                  {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select></div>
            </div>
            <div className="field"><label>Reason (required, audited)</label>
              <input value={form.reason} placeholder="e.g. Called back reporter: 4 people confirmed on roof" onChange={(e) => setForm({ ...form, reason: e.target.value })} /></div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button className="btn primary" disabled={busy} onClick={() => submit()}>Save decision</button>
              <button className="btn" disabled={busy || !(inc.recommended_resources || []).length} onClick={() => submit({ approve_resources: true })}>Approve recommended resources</button>
              {inc.duplicate_group && <button className="btn" disabled={busy} onClick={() => submit({ duplicate_group: "" })}>Not a duplicate: detach</button>}
              <button className="btn ghost" disabled={busy} onClick={reanalyze} title="Run this report through the agents again">Re-run agents</button>
            </div>
            <p className="muted" style={{ fontSize: 11.5, margin: 0 }}>Approving commits inventory in RESQMESH only. It does not contact any dispatch system.</p>
          </div>
        </section>

        {inc.audit?.length > 0 && (
          <section>
            <h3>Audit log</h3>
            {inc.audit.map((a) => (
              <div key={a.id} style={{ fontSize: 12, padding: "3px 0" }}>
                <span className="mono muted">{fmtDateTime(a.at)}</span> · <b>{a.actor}</b> {a.action.replace(/_/g, " ")}
                {a.after && typeof a.after === "string" && <> → <b>{a.after}</b></>} {a.reason && <span className="muted">"{a.reason}"</span>}
              </div>
            ))}
          </section>
        )}
      </aside>
    </>
  );
}

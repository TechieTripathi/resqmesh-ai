import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { SEV_LABEL, fmtTime, fmtDateTime, label, ago } from "../util.js";
import { SevBadge, Conf, ModeTag, LocTag, Markdown } from "./common.jsx";

/* ------------------------------------------------------------------ Intake */
const AGENTS = [
  { key: "Text Agent", d: "Reads Hindi / English / Hinglish text" },
  { key: "Vision Agent", d: "Analyses photo or video" },
  { key: "Audio Agent", d: "Transcribes and translates voice" },
  { key: "Geo Resolver", d: "GPS or known locality only" },
  { key: "Duplicate Detection Agent", d: "Embeddings + place + time" },
  { key: "Severity Assessment Agent", d: "Transparent scoring of facts" },
  { key: "Resource Allocation Agent", d: "Matches needs to inventory" },
];

const SAMPLES = [
  { t: "EN · roof", text: "Please help, 4 of us including my 80 year old grandmother are on the roof at Bahadurpur near the water tank. Water reached the first floor." },
  { t: "HI · medical", text: "मीठापुर में मेरे पिताजी बेहोश हो गए हैं, घर में घुटने तक पानी है, एम्बुलेंस भेजिए।" },
  { t: "Hinglish · dup", text: "Kankarbagh road no 4 wale ghar ki chhat par do buzurg abhi bhi fanse hain, naav nahi aayi" },
  { t: "No location", text: "Our lane is flooded and my neighbour's child has fever, we have no clean drinking water." },
];

export function IntakePanel({ onCreated, onOpen, toast, aiOn }) {
  const [text, setText] = useState("");
  const [file, setFile] = useState(null);
  const [lat, setLat] = useState("");
  const [lng, setLng] = useState("");
  const [source, setSource] = useState("web_upload");
  const [useAi, setUseAi] = useState(true);
  const [running, setRunning] = useState(-1);
  const [result, setResult] = useState(null);
  const fileRef = useRef();
  const timer = useRef();

  const kind = file ? file.type.split("/")[0] : "text";
  const active = AGENTS.filter((a) =>
    a.key === "Vision Agent" ? ["image", "video"].includes(kind)
      : a.key === "Audio Agent" ? kind === "audio"
      : a.key === "Text Agent" ? kind !== "audio" && (!!text.trim() || kind === "text") : true);

  async function submit() {
    if (!text.trim() && !file) return toast("Add text or attach a file", true);
    const fd = new FormData();
    fd.append("text", text);
    fd.append("source", source);
    fd.append("use_ai", useAi ? "true" : "false");
    if (lat && lng) { fd.append("lat", lat); fd.append("lng", lng); }
    if (file) fd.append("file", file);
    setResult(null);
    setRunning(0);
    let i = 0;
    timer.current = setInterval(() => { i = Math.min(i + 1, active.length - 1); setRunning(i); }, useAi && aiOn ? 1400 : 250);
    try {
      const inc = await api.submit(fd);
      setResult(inc);
      setText(""); setFile(null); setLat(""); setLng("");
      onCreated();
    } catch (e) { toast(e.message, true); }
    finally { clearInterval(timer.current); setRunning(-1); }
  }

  function useGps() {
    if (!navigator.geolocation) return toast("Geolocation not available", true);
    navigator.geolocation.getCurrentPosition((p) => { setLat(p.coords.latitude.toFixed(5)); setLng(p.coords.longitude.toFixed(5)); },
      () => toast("Could not read GPS", true));
  }

  const traceFor = (k) => result?.trace?.find((t) => t.agent === k);

  return (
    <div className="intake">
      <div>
        <div className="samples">
          <span className="muted" style={{ fontSize: 12 }}>Try:</span>
          {SAMPLES.map((s) => <button key={s.t} className="chip" onClick={() => setText(s.text)}>{s.t}</button>)}
        </div>
        <div className="field">
          <label>Report text (Hindi, English or Hinglish)</label>
          <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. कंकड़बाग में 3 लोग छत पर फंसे हैं… / Water rising, 5 people on roof near…" />
        </div>
        <div className="field">
          <label>Evidence: photo, voice note or short video (≤ 20 MB)</label>
          <div className={`drop ${file ? "has" : ""}`} onClick={() => fileRef.current.click()}
            onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); setFile(e.dataTransfer.files[0]); }}>
            {file ? <>📎 {file.name} <span className="muted">({(file.size / 1e6).toFixed(1)} MB · {file.type})</span> <button className="btn sm ghost" onClick={(e) => { e.stopPropagation(); setFile(null); }}>remove</button></>
              : "Drop a file here or click to choose"}
          </div>
          <input ref={fileRef} type="file" hidden accept="image/*,audio/*,video/*" onChange={(e) => setFile(e.target.files[0] || null)} />
        </div>
        <div className="row">
          <div className="field"><label>Reporter GPS lat (optional)</label><input value={lat} onChange={(e) => setLat(e.target.value)} placeholder="25.6040" /></div>
          <div className="field"><label>lng</label><input value={lng} onChange={(e) => setLng(e.target.value)} placeholder="85.1610" /></div>
          <div className="field"><label>Channel</label>
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              {["web_upload", "sms", "whatsapp", "helpline_call", "social_media", "voice_note"].map((s) => <option key={s}>{s}</option>)}
            </select></div>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <button className="btn primary" onClick={submit} disabled={running >= 0}>{running >= 0 ? "Agents working…" : "Submit & analyse"}</button>
          <button className="btn ghost sm" onClick={useGps}>Use my GPS</button>
          <label style={{ fontSize: 12.5, display: "flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> Use Gemini {aiOn ? "" : "(not configured: rules will run)"}
          </label>
        </div>
        <p className="muted" style={{ fontSize: 11.5 }}>Uploads are stored as real reports (not simulated). The original text, file and timestamp are kept unchanged.</p>
      </div>

      <div>
        <div className="pipeline">
          <div className="muted" style={{ fontSize: 11.5, textTransform: "uppercase", letterSpacing: ".1em" }}>Orchestrator pipeline</div>
          {AGENTS.map((a) => {
            const on = active.includes(a);
            const idx = active.indexOf(a);
            const t = traceFor(a.key);
            const cls = !on ? "skip" : t ? (t.mode === "fallback" ? "fb" : "ok") : running >= 0 && idx === running ? "run" : running > idx ? "ok" : "";
            return (
              <div key={a.key} className={`step ${cls}`}>
                <span className="ic" />
                <span><b>{a.key}</b><small>{t?.note || a.d}</small></span>
                <span className="mono muted">{t ? `${t.mode} · ${t.ms}ms` : on ? "" : "not needed"}</span>
              </div>
            );
          })}
        </div>
        {result && (
          <div className="card" style={{ marginTop: 12, padding: 12, borderColor: `var(--${result.effective_severity})` }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <SevBadge s={result.effective_severity} /><b className="mono">{result.id}</b><ModeTag mode={result.ai_mode} /><LocTag src={result.location_source} />
              {result.duplicate_group && <span className="tag grp">DUPLICATE → {result.duplicate_group}</span>}
              <Conf v={result.confidence} />
            </div>
            <p style={{ margin: "8px 0" }}>{result.summary}</p>
            <p className="muted" style={{ fontSize: 12.5, margin: "0 0 8px" }}>{result.reasoning}</p>
            <button className="btn sm" onClick={() => onOpen(result.id)}>Open full analysis →</button>
          </div>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ Duplicates */
export function DuplicatesPanel({ groups, onOpen }) {
  if (!groups.length) return <div className="empty">No duplicate groups detected yet.</div>;
  return (
    <div className="groups">
      {groups.map((g) => (
        <div key={g.group} className="grp">
          <div className="grp-h">
            <SevBadge s={g.severity} /><b className="mono">{g.group}</b>
            <span className="tag grp">{g.size} reports → 1 incident</span>
            <span className="muted" style={{ fontSize: 12 }}>{g.locality || "unverified location"} · {fmtTime(g.first_seen)}–{fmtTime(g.last_seen)} · {g.languages.join("/")}</span>
          </div>
          {g.members.map((m) => (
            <div key={m.id} className="grp-m" onClick={() => onOpen(m.id)}>
              <span className="mono">{m.id}</span> <span className="tag">{m.source}</span> {m.is_simulated && <span className="tag sim">SIM</span>}{" "}
              {m.duplicate_score != null ? <span className="muted">match {Math.round(m.duplicate_score * 100)}% vs {m.duplicate_of}</span> : <span className="muted">first report</span>}
              <p>{(m.raw_text || m.summary || "").slice(0, 160)}</p>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ Resources */
export function ResourcesPanel({ resources }) {
  return (
    <div>
      <p className="muted" style={{ marginTop: 0, fontSize: 12.5 }}>
        Demand = AI-recommended resources for open incidents awaiting approval (a duplicate group counts once). Committed = approved by an operator.
      </p>
      {resources.map((r) => {
        const max = Math.max(r.total, r.recommended, 1);
        return (
          <div key={r.type} className="res">
            <div><b>{r.label}</b><div className="muted" style={{ fontSize: 11.5 }} lang="hi">{r.label_hi}</div></div>
            <div>
              <div className="track" title={`available ${r.available}, committed ${r.committed}, demand ${r.recommended}`}>
                <div className="avail" style={{ width: `${(r.available / max) * 100}%` }} />
                <div className="comm" style={{ left: `${(r.available / max) * 100}%`, width: `${(r.committed / max) * 100}%` }} />
                <div className={`need ${r.shortfall ? "short" : ""}`} style={{ width: `${(r.recommended / max) * 100}%` }} />
              </div>
            </div>
            <div className="nums">
              need <b style={{ color: r.shortfall ? "var(--critical)" : "var(--text)" }}>{r.recommended}</b> / avail {r.available} / total {r.total} {r.unit}
              {r.shortfall > 0 && <div style={{ color: "var(--critical)" }}>shortfall {r.shortfall}</div>}
            </div>
          </div>
        );
      })}
      <div className="muted" style={{ fontSize: 11.5, marginTop: 8, display: "flex", gap: 14 }}>
        <span><span className="dot" style={{ background: "rgba(34,197,94,.6)" }} /> available</span>
        <span><span className="dot" style={{ background: "rgba(34,211,238,.7)" }} /> committed</span>
        <span><span className="dot" style={{ background: "var(--high)" }} /> recommended demand</span>
        <span><span className="dot" style={{ background: "var(--critical)" }} /> demand exceeds availability</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ Situation report */
export function SitrepPanel({ toast, aiOn }) {
  const [rep, setRep] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.latestSitrep().then(setRep).catch(() => {}); }, []);
  async function gen() {
    setBusy(true);
    try { setRep(await api.sitrep(true)); } catch (e) { toast(e.message, true); } finally { setBusy(false); }
  }
  return (
    <div>
      <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 12, flexWrap: "wrap" }}>
        <button className="btn primary" onClick={gen} disabled={busy}>{busy ? "Communication Agent writing…" : "Generate situation report (EN + हिंदी)"}</button>
        {rep && <><ModeTag mode={rep.mode} /><span className="muted" style={{ fontSize: 12 }}>generated {fmtDateTime(rep.created_at)}</span></>}
        {!aiOn && <span className="tag warn">Gemini not configured: template report</span>}
      </div>
      {rep ? (
        <div className="sitrep">
          <div><div className="muted" style={{ fontSize: 11.5, marginBottom: 6 }}>ENGLISH <button className="btn sm ghost" onClick={() => navigator.clipboard.writeText(rep.english)}>copy</button></div><Markdown text={rep.english} /></div>
          <div lang="hi"><div className="muted" style={{ fontSize: 11.5, marginBottom: 6 }}>हिंदी <button className="btn sm ghost" onClick={() => navigator.clipboard.writeText(rep.hindi)}>copy</button></div><Markdown text={rep.hindi} /></div>
        </div>
      ) : <div className="empty">No report yet. Generate one from the current incident board.</div>}
    </div>
  );
}

/* ------------------------------------------------------------------ Audit */
export function AuditPanel({ rows, onOpen }) {
  if (!rows.length) return <div className="empty">No operator actions yet.</div>;
  return (
    <table className="audit">
      <thead><tr><th>Time</th><th>Incident</th><th>Actor</th><th>Action</th><th>Change</th><th>Reason</th></tr></thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.id}>
            <td className="mono">{fmtDateTime(a.at)}</td>
            <td>{a.incident_id ? <a href="#" onClick={(e) => { e.preventDefault(); onOpen(a.incident_id); }} className="mono">{a.incident_id}</a> : "-"}</td>
            <td>{a.actor}</td><td>{a.action.replace(/_/g, " ")}</td>
            <td className="muted">{typeof a.before === "string" ? a.before : ""}{typeof a.after === "string" ? ` → ${a.after}` : ""}</td>
            <td>{a.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export { label, ago, SEV_LABEL };

import React from "react";
import { SEV_LABEL, pct } from "../util.js";

export const sevColor = (s) => `var(--${s || "low"})`;

export function SevBadge({ s }) {
  return <span className="badge" style={{ "--c": sevColor(s) }}>{SEV_LABEL[s] || s}</span>;
}

export function Conf({ v }) {
  return (
    <span className="conf" title="AI confidence in the extracted facts">
      <i><b style={{ width: pct(v) }} /></i>
      <span className="mono">{pct(v)}</span>
    </span>
  );
}

export function ModeTag({ mode }) {
  if (mode === "gemini") return <span className="tag ai" title="Analysed by Gemini">GEMINI</span>;
  if (mode === "mixed") return <span className="tag ai">MIXED</span>;
  return <span className="tag warn" title="Rule-based fallback: Gemini not used">RULES</span>;
}

export function LocTag({ src }) {
  if (src === "gps") return <span className="tag" title="Reporter device GPS">GPS</span>;
  if (src === "gazetteer") return <span className="tag" title="Matched a known locality; approximate centroid">≈ LOCALITY</span>;
  return <span className="tag warn" title="No GPS and no known locality: not mapped">LOCATION UNVERIFIED</span>;
}

/** Tiny markdown renderer for sitreps: headings, bullets, bold, italics. */
export function Markdown({ text }) {
  const inline = (s, k) => {
    const parts = s.split(/(\*\*[^*]+\*\*|_[^_]+_)/g);
    return parts.map((p, i) =>
      p.startsWith("**") ? <strong key={k + i}>{p.slice(2, -2)}</strong>
        : p.startsWith("_") && p.endsWith("_") && p.length > 2 ? <em key={k + i}>{p.slice(1, -1)}</em>
        : p
    );
  };
  const out = [];
  let list = [];
  const flush = () => { if (list.length) { out.push(<ul key={"u" + out.length}>{list}</ul>); list = []; } };
  (text || "").split("\n").forEach((line, i) => {
    const t = line.trim();
    if (/^[-*•]\s+/.test(t)) { list.push(<li key={i}>{inline(t.replace(/^[-*•]\s+/, ""), i)}</li>); return; }
    if (/^\d+\.\s+/.test(t) && !t.startsWith("#")) { list.push(<li key={i}>{inline(t.replace(/^\d+\.\s+/, ""), i)}</li>); return; }
    flush();
    const h = t.match(/^(#{1,6})\s+(.*)$/);
    if (h && h[1].length >= 3) out.push(<h3 key={i}>{inline(h[2], i)}</h3>);
    else if (h) out.push(<h2 key={i}>{inline(h[2], i)}</h2>);
    else if (/^(-{3,}|\*{3,})$/.test(t)) out.push(<hr key={i} style={{ border: 0, borderTop: "1px solid var(--line)" }} />);
    else if (t) out.push(<p key={i}>{inline(t, i)}</p>);
  });
  flush();
  return <div className="md">{out}</div>;
}

import React, { useMemo } from "react";
import { MapContainer, TileLayer, Marker, Popup } from "react-leaflet";
import L from "leaflet";
import { SEV_LABEL, label } from "../util.js";

const SIZE = { critical: 22, high: 18, medium: 15, low: 12 };

// Locality-centroid pins would stack exactly; spread them a little (deterministic) and mark them approximate.
function jitter(id, lat, lng) {
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const a = (h % 360) * (Math.PI / 180);
  const r = 0.0012 + ((h >> 9) % 10) * 0.00025;
  return [lat + r * Math.sin(a), lng + r * Math.cos(a)];
}

function icon(sev, approx, pulse) {
  const s = SIZE[sev] || 12;
  return L.divIcon({
    className: "",
    iconSize: [s, s],
    html: `<div class="pin ${approx ? "approx" : ""} ${pulse ? "pulse" : ""}" style="--c:var(--${sev});--s:${s}px"></div>`,
  });
}

export default function IncidentMap({ incidents, center, onSelect }) {
  const mapped = useMemo(() => incidents.filter((i) => i.lat != null && i.status !== "false_report"), [incidents]);
  const unmapped = incidents.filter((i) => i.lat == null && !["false_report", "resolved"].includes(i.status));
  const order = { low: 0, medium: 1, high: 2, critical: 3 };

  return (
    <div className="map-wrap">
      <MapContainer center={[center.lat, center.lng]} zoom={center.zoom} scrollWheelZoom>
        <TileLayer
          className="dark-tiles"
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {[...mapped]
          .sort((a, b) => order[a.effective_severity] - order[b.effective_severity])
          .map((i) => {
            const approx = i.location_source !== "gps";
            const pos = approx ? jitter(i.id, i.lat, i.lng) : [i.lat, i.lng];
            const open = !["resolved"].includes(i.status);
            return (
              <Marker key={i.id} position={pos} opacity={open ? 1 : 0.4} zIndexOffset={order[i.effective_severity] * 100}
                icon={icon(i.effective_severity, approx, open && i.effective_severity === "critical" && i.status === "new")}>
                <Popup>
                  <div style={{ display: "grid", gap: 4, maxWidth: 260 }}>
                    <div><b>{i.id}</b> · <span style={{ color: `var(--${i.effective_severity})` }}>{SEV_LABEL[i.effective_severity]}</span>
                      {i.is_simulated && <span className="tag sim" style={{ marginLeft: 6 }}>SIM</span>}</div>
                    <div>{i.summary}</div>
                    <div className="muted">{i.location_match} · {approx ? "approximate (locality)" : "GPS"}</div>
                    <div className="muted">{(i.extraction?.hazards || []).map(label).join(", ")}</div>
                    <button className="btn sm" onClick={() => onSelect(i.id)}>Open details</button>
                  </div>
                </Popup>
              </Marker>
            );
          })}
      </MapContainer>
      <div className="map-legend">
        {["critical", "high", "medium", "low"].map((s) => (
          <div key={s} style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <span className="dot" style={{ background: `var(--${s})` }} /> {SEV_LABEL[s]}
          </div>
        ))}
        <div className="muted" style={{ marginTop: 2 }}>dashed = approximate locality</div>
      </div>
      {unmapped.length > 0 && (
        <div className="map-unverified">
          <b style={{ color: "var(--sim)" }}>{unmapped.length} not mapped: location unverified</b>
          <div className="muted" style={{ margin: "2px 0 4px" }}>No GPS or known locality. Call back to confirm.</div>
          {unmapped.slice(0, 5).map((i) => (
            <button key={i.id} onClick={() => onSelect(i.id)}>
              <span className="mono">{i.id}</span> · {SEV_LABEL[i.effective_severity]} · {(i.summary || "").slice(0, 38)}…
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

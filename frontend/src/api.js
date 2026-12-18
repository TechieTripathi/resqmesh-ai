const BASE = import.meta.env.VITE_API_BASE || "";

async function call(method, path, body, isForm = false) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    if (isForm) opts.body = body;
    else {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
  }
  const res = await fetch(`${BASE}${path}`, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail;
    throw new Error(detail || `${res.status} ${res.statusText}`);
  }
  return data;
}

export const api = {
  health: () => call("GET", "/api/health"),
  config: () => call("GET", "/api/config"),
  stats: () => call("GET", "/api/stats"),
  incidents: () => call("GET", "/api/incidents"),
  incident: (id) => call("GET", `/api/incidents/${id}`),
  override: (id, body) => call("PATCH", `/api/incidents/${id}`, body),
  reanalyzeOne: (id, useAi = true) => call("POST", `/api/incidents/${id}/reanalyze?use_ai=${useAi}`),
  submit: (form) => call("POST", "/api/reports", form, true),
  duplicates: () => call("GET", "/api/duplicates"),
  resources: () => call("GET", "/api/resources"),
  areas: () => call("GET", "/api/areas"),
  audit: () => call("GET", "/api/audit?limit=100"),
  sitrep: (useAi) => call("POST", "/api/sitrep", { use_ai: useAi }),
  latestSitrep: () => call("GET", "/api/sitrep/latest"),
  reanalyze: (useAi = true) => call("POST", `/api/reanalyze?use_ai=${useAi}`),
  reset: () => call("POST", "/api/demo/reset"),
};

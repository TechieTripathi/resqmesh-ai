# RESQMESH AI

**Turning fragmented emergency information into coordinated disaster response intelligence.**
Open Innovation / AI for India: a multimodal, multi-agent flood-response triage platform built on Google Gemini.

Citizens send photos, videos, voice notes and texts in Hindi, English or Hinglish. RESQMESH runs each report through
specialised agents, groups duplicate reports, scores severity with an explanation, recommends rescue resources, and
writes bilingual situation reports. A human operator verifies everything. **Nothing is dispatched automatically.**

**Live demo:** https://resqmesh-219974897250.asia-south1.run.app (Cloud Run, Gemini via Vertex AI)

> The bundled dataset is a **SIMULATED** flood exercise in Patna, Bihar. Every simulated record is labelled SIM in the UI and API.

## Architecture

```
report ─► Orchestrator ─┬─ Text Agent    (Gemini structured extraction, HI/EN/Hinglish)
                        ├─ Vision Agent  (Gemini on photo / video + caption)
                        └─ Audio Agent   (Gemini transcription + translation)
                        ▼ merge facts
          Geo Resolver (reporter GPS or known-locality gazetteer only, never LLM-guessed)
                        ▼
          Duplicate Detection Agent (Gemini multilingual embeddings + facts + distance + time)
                        ▼
          Severity Assessment Agent (transparent points-based rules over extracted facts)
                        ▼
          Resource Allocation Agent (needs → inventory, status = RECOMMENDED)
                        ▼
          Dashboard ─► Operator review (override, approve, detach, audit log)
          Communication Agent ─► English + Hindi SITREP on demand
```

Every agent writes a trace entry (mode `gemini` / `fallback` / `rules`, duration, note) shown in the incident drawer.
If Gemini fails (no key, quota, network, invalid JSON) the agent retries once and then falls back to rule-based logic,
and the dashboard shows **degraded** mode.

### Responsible-AI choices
- **LLM extracts, rules decide.** Severity points are listed factor by factor; thresholds are Critical ≥ 60, High ≥ 40, Medium ≥ 20.
- **No fabrication.** Unknown people counts stay `null`; coordinates come only from GPS or the gazetteer; otherwise "location unverified", not mapped.
- **Uncertainty shown.** Confidence, uncertainties and location source on every incident.
- **Human in the loop.** Severity/status overrides and resource approvals require a reason and are audited.
- **Evidence preserved.** The original text, file and timestamps are stored unchanged, separately from AI output.

## Project layout

```
resqmesh/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI routes + static dashboard
│   │   ├── orchestrator.py    central agent pipeline, batch re-analysis
│   │   ├── services.py        stats, duplicate groups, resources, sitrep, overrides, seeding
│   │   ├── gemini_client.py   Gemini wrapper: structured JSON, retry, model fallback, health
│   │   ├── geo.py             gazetteer + GPS resolution
│   │   ├── schemas.py         Gemini response schemas + API models
│   │   ├── db.py              SQLite schema and helpers
│   │   └── agents/            perception (text/vision/audio), duplicate, severity, resources, communication
│   ├── data/sample_reports.json   26 SIMULATED reports, 5 expected duplicate clusters
│   └── requirements.txt
├── frontend/                  React + Vite + Leaflet dashboard
├── Dockerfile                 single container: builds the UI, serves UI + API
└── .env.example
```

## Run locally

Requirements: Python 3.11+, Node 20+.

```bash
cp .env.example .env            # add GEMINI_API_KEY (optional: without it, rule-based fallback runs)

# backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8080 --reload

# frontend (second terminal) - dev server with hot reload, proxies /api to :8080
cd frontend
npm install && npm run dev      # http://localhost:5173

# or build once and let FastAPI serve it at http://localhost:8080
npm run build
```

On first start the database is seeded with the simulated dataset using the offline rules (instant, no API quota).
With a key configured, press **Run Gemini on all reports** to re-analyse everything with Gemini.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | (none) | Gemini API key (Google AI Studio). Without it or Vertex, every agent uses its rule-based fallback. |
| `GOOGLE_GENAI_USE_VERTEXAI` | `false` | `true` = call Gemini through Vertex AI with the runtime service account (no key). |
| `GOOGLE_CLOUD_PROJECT` / `GOOGLE_CLOUD_LOCATION` | (none) / `global` | Vertex AI project and endpoint for generation. |
| `GEMINI_EMBED_LOCATION` | `us-central1` | Vertex AI region for embeddings (not served on `global`). |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Model for extraction and sitreps. |
| `GEMINI_FALLBACK_MODELS` | `gemini-3-flash-preview,gemini-3.1-flash-lite,gemini-2.5-flash` | Tried in order if the model above returns 404. |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` | Multilingual embeddings for duplicate detection. |
| `DATABASE_PATH` | `backend/data/resqmesh.db` | SQLite file. |
| `UPLOAD_DIR` | `backend/data/uploads` | Uploaded evidence files. |
| `SEED_ON_START` | `true` | Load the simulated dataset when the DB is empty. |
| `MAX_UPLOAD_MB` | `20` | Upload size cap (Gemini inline media limit). |
| `DUP_THRESHOLD`, `DUP_TIME_WINDOW_H`, `DUP_MAX_DISTANCE_KM` | `0.6`, `8`, `1.5` | Duplicate detection tuning. |

## API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/reports` | multipart: `text`, `file`, `lat`, `lng`, `source`, `use_ai` → analysed incident with agent trace |
| GET | `/api/incidents`, `/api/incidents/{id}` | ranked list / full detail (original report, extraction, factors, trace, audit) |
| PATCH | `/api/incidents/{id}` | operator override: `severity`, `status`, `duplicate_group`, `approve_resources`, `reason` |
| GET | `/api/stats`, `/api/duplicates`, `/api/resources`, `/api/areas`, `/api/audit` | dashboard read models |
| POST | `/api/sitrep` | English + Hindi situation report |
| POST | `/api/reanalyze` | background Gemini re-analysis of all reports |
| POST | `/api/demo/reset` | wipe and reseed the simulated dataset |
| GET | `/api/health` | AI mode (gemini / degraded / fallback), model, call counters |

Interactive docs: `http://localhost:8080/docs`.

Example:
```bash
curl -F text="कंकड़बाग में 3 लोग छत पर फंसे हैं, पानी बढ़ रहा है" -F source=sms localhost:8080/api/reports
curl -F text="Water at our door" -F file=@flood.jpg -F lat=25.61 -F lng=85.14 localhost:8080/api/reports
```

## Deploy to Google Cloud Run

**Option A: Vertex AI (no API key; this is how the live demo runs).** The Cloud Run service account needs
Vertex AI access (`roles/aiplatform.user`, or Editor on the default compute account).

```bash
gcloud run deploy resqmesh --source . --region asia-south1 \
  --set-env-vars GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=$PROJECT,GOOGLE_CLOUD_LOCATION=global,GEMINI_EMBED_LOCATION=us-central1 \
  --memory 1Gi --cpu 1 --min-instances 1 --max-instances 1 --no-cpu-throttling --timeout 300 \
  --allow-unauthenticated
# then analyse the seeded data with Gemini:
curl -X POST "https://<service-url>/api/reanalyze?use_ai=true"
```

**Option B: Gemini API key from Secret Manager.**

```bash
PROJECT=your-project REGION=asia-south1
gcloud config set project $PROJECT
gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com

# store the key in Secret Manager (never in the image)
printf '%s' "$GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
gcloud secrets add-iam-policy-binding gemini-api-key \
  --member="serviceAccount:$(gcloud projects describe $PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor

# build from source (uses the Dockerfile) and deploy
gcloud run deploy resqmesh --source . --region $REGION \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest \
  --memory 1Gi --cpu 1 --max-instances 1 --timeout 300 \
  --allow-unauthenticated        # demo only: remove and use IAP / auth for real use
```

Notes: `--max-instances 1` keeps the SQLite demo consistent. Cloud Run's filesystem is ephemeral, so the demo reseeds
on cold start. For production move reports/incidents to Firestore or Cloud SQL and evidence files to Cloud Storage.

## Demo script (5 minutes)
1. Dashboard: 26 simulated reports → 19 unique incidents, 5 duplicate groups, map, priority queue.
2. **New report intake** → use a sample chip or upload a flood photo with a Hindi caption → watch the agent pipeline.
3. Submit the *Hinglish · dup* sample → it joins duplicate group DG-01 (Kankarbagh).
4. Open the incident: original evidence, extracted facts, severity factors, confidence, uncertainty, agent trace.
5. Override the severity with a reason, approve resources → audit log and resource bars update.
6. **Situation report** → English and Hindi SITREP.

## Known limits (POC)
- Gazetteer covers demo localities in Patna only; real deployments need an authoritative district gazetteer.
- Duplicate thresholds and the embedding similarity band (`EMB_LO/EMB_HI` in `agents/duplicate.py`) need calibration on real data.
- No authentication or roles yet; single-instance SQLite.

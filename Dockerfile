# ---------- 1. build the React dashboard
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- 2. Python API + static dashboard
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/tmp/resqmesh.db UPLOAD_DIR=/tmp/uploads FRONTEND_DIST=/app/frontend/dist PORT=8080
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/data/sample_reports.json ./data/sample_reports.json
COPY --from=web /web/dist /app/frontend/dist
RUN useradd -m resq && chown -R resq /app
USER resq
EXPOSE 8080
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1

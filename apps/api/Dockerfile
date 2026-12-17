FROM node:22-bookworm-slim AS dashboard
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/web/next.config.mjs apps/web/postcss.config.mjs apps/web/tsconfig.json ./
COPY apps/web/public ./public
COPY apps/web/app ./app
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY apps/api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/api/jobmate ./jobmate
COPY infra/migrations ./migrations
COPY --from=dashboard /web/out ./workspace
RUN useradd --system --no-log-init --uid 10001 jobmate
USER 10001
EXPOSE 8000
CMD ["uvicorn", "jobmate.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]

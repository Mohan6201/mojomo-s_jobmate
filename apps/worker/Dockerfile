FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY apps/worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/worker/jobmate_worker ./jobmate_worker
COPY infra/job-boards.json ./job-boards.json
RUN useradd --system --no-log-init --uid 10001 jobmate
USER 10001
CMD ["python", "-m", "jobmate_worker.worker"]

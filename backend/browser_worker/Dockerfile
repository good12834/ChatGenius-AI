"""Reference Dockerfile for the isolated browser worker.

Build from the repository root:

    docker build -f backend/browser_worker/Dockerfile -t chatgenius-browser-worker .

This file is part of the mandatory Phase 10.1 isolation release gate. It has
NOT been built or verified in this workspace (Docker is not installed here).
"""

FROM mcr.microsoft.com/playwright/python:v1.66.1-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    BROWSER_WORKER_PORT=5055 \
    BROWSER_WORKER_MAX_SESSIONS=2

WORKDIR /app

COPY backend/browser_worker/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend

# Non-root user; the browser and app never run as root.
RUN useradd --create-home --uid 10001 worker \
    && chown -R worker:worker /app
USER worker

EXPOSE 5055

CMD ["python", "backend/browser_worker/run.py"]

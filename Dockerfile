FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/src:/app
COPY requirements.txt .
# Playwright's bundled Node needs libatomic1, which python:slim lacks (without it the
# install step fails with exit code 127 on both amd64 and arm64).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt \
 && python -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

COPY src ./src
COPY web ./web
COPY vendor ./vendor
COPY data ./data
COPY demo_sites ./demo_sites
COPY evals ./evals
COPY scripts ./scripts
COPY pytest.ini .
COPY tests ./tests

# State lives in Postgres and on mounted volumes (/app/runs, /app/workspaces), never in the container.
EXPOSE 8000
CMD ["sh", "scripts/entrypoint.sh"]

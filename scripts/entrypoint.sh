#!/bin/sh
set -e
# Wait for Postgres, load the WCAG knowledge base on first start, then serve.
python - <<'PY'
import time, psycopg, os
for i in range(60):
    try:
        psycopg.connect(os.environ["DATABASE_URL"]).close(); break
    except Exception:
        time.sleep(1)
PY
python - <<'PY'
import psycopg
from accessagent.config import get_settings
from accessagent.rag.kb import build_kb, kb_ready
from accessagent.rag.slugs import SLUGS
s = get_settings()
with psycopg.connect(s.database_url) as c:
    if not kb_ready(c):
        print("loaded", build_kb(c, s.wcag_dir, SLUGS), "WCAG chunks")
PY
exec uvicorn web.app:app --host 0.0.0.0 --port 8000

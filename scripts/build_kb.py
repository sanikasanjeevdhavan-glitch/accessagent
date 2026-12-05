"""Load the downloaded WCAG corpus into Postgres (run once, and after re-fetching)."""
import psycopg

from accessagent.config import get_settings
from accessagent.rag.kb import build_kb
from accessagent.rag.slugs import SLUGS

s = get_settings()
with psycopg.connect(s.database_url) as conn:
    n = build_kb(conn, s.wcag_dir, SLUGS)
print(f"loaded {n} WCAG chunks")

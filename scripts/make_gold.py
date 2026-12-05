"""Record the seeded barriers of each demo site as its gold file (gold.json).

Run once after editing a demo site. The evaluation harness compares the
agent's final audit against this list.
"""
import json
from collections import Counter
from pathlib import Path

from accessagent.browser.auditor import audit_site
from accessagent.browser.server import SiteServer

ROOT = Path(__file__).resolve().parents[1] / "demo_sites"

for site in sorted(p for p in ROOT.iterdir() if p.is_dir()):
    with SiteServer(site) as url:
        res = audit_site(site, url)
    gold = [{"rule": v.rule, "target": v.target, "page": v.page, "sc": v.sc, "impact": v.impact}
            for v in res.violations]
    (site / "gold.json").write_text(json.dumps({"site": site.name, "violations": gold}, indent=2))
    print(site.name, len(gold), dict(Counter(v["rule"] for v in gold)))

"""Download WCAG 2.2 success-criterion text and Understanding docs from the
official W3C source repository (github.com/w3c/wcag) into data/wcag/.

The files are W3C documents under the W3C Document License; we only store
them locally as the retrieval corpus for the agent.
"""
import pathlib
import sys
import httpx

RAW = "https://raw.githubusercontent.com/w3c/wcag/main"
OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "wcag"

from accessagent.rag.slugs import SLUGS


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    found = 0
    with httpx.Client(timeout=20) as client:
        for slug in SLUGS:
            for kind in ("guidelines/sc", "understanding"):
                for ver in ("20", "21", "22"):
                    r = client.get(f"{RAW}/{kind}/{ver}/{slug}.html")
                    if r.status_code == 200:
                        name = "sc" if kind.startswith("guidelines") else "understanding"
                        (OUT / f"{slug}.{name}.html").write_text(r.text, encoding="utf-8")
                        found += 1
                        break
    print(f"saved {found} files to {OUT}")
    return 0

if __name__ == "__main__":
    sys.exit(main())

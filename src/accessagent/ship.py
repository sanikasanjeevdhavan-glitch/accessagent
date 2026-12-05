"""Open a GitHub pull request with the approved changes (only after human approval).

Configured with GITHUB_TOKEN (fine-grained token with contents + pull-request
write on one repository), GITHUB_REPO ("owner/name") and GITHUB_SITE_PATH (folder
in that repo holding the site, default "demo_sites/<project>"). Without them the
approved changes are still saved as runs/<run_id>/approved.patch.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

import httpx

API = "https://api.github.com"


def github_configured() -> bool:
    return bool(os.getenv("GITHUB_TOKEN") and os.getenv("GITHUB_REPO"))


def open_pull_request(run_id: str, final_dir: Path, project: str, info: dict) -> dict:
    if not github_configured():
        return {"skipped": "GitHub not configured; patch file written instead"}
    token, repo = os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPO"]
    base_path = os.getenv("GITHUB_SITE_PATH", f"demo_sites/{project}").strip("/")
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    with httpx.Client(base_url=API, headers=h, timeout=30) as gh:
        default = gh.get(f"/repos/{repo}").json()["default_branch"]
        sha = gh.get(f"/repos/{repo}/git/ref/heads/{default}").json()["object"]["sha"]
        branch = f"accessagent/{run_id}"
        gh.post(f"/repos/{repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": sha}).raise_for_status()
        for f in sorted(final_dir.iterdir()):
            if f.suffix not in {".html", ".css", ".vtt"}:
                continue
            path = f"{base_path}/{f.name}"
            cur = gh.get(f"/repos/{repo}/contents/{path}", params={"ref": branch})
            body = {"message": f"AccessAgent: accessibility fixes for {f.name}", "branch": branch,
                    "content": base64.b64encode(f.read_bytes()).decode()}
            if cur.status_code == 200:
                if base64.b64decode(cur.json()["content"]) == f.read_bytes():
                    continue
                body["sha"] = cur.json()["sha"]
            gh.put(f"/repos/{repo}/contents/{path}", json=body).raise_for_status()
        lines = [f"- `{e['file']}`: {e['rationale']} (WCAG {e['sc']})" for e in info.get("edits", [])]
        pr = gh.post(f"/repos/{repo}/pulls", json={
            "title": f"Accessibility fixes for {project} (AccessAgent run {run_id})", "head": branch, "base": default,
            "body": "Approved by a human reviewer in AccessAgent.\n\n" + "\n".join(lines)})
        pr.raise_for_status()
        return {"pr_url": pr.json()["html_url"]}

import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@/accessagent?host=/tmp")
if Path("/opt/pw-browsers/chromium").exists():
    os.environ.setdefault("CHROMIUM_PATH", "/opt/pw-browsers/chromium")


@pytest.fixture
def tmp_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACES_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("RUNS_DIR", str(tmp_path / "runs"))
    return tmp_path


@pytest.fixture
def conn():
    from accessagent.memory.store import connect
    c = connect(os.environ["DATABASE_URL"])
    yield c
    c.close()


@pytest.fixture
def project_name():
    return f"test-{uuid.uuid4().hex[:6]}"

"""Fixtures for companion tests. All data is synthetic."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from lallite.core.app import LalLite

A = "agent:test"


@pytest.fixture()
def app(tmp_path: Path):
    a = LalLite(tmp_path / "data")
    yield a
    a.close()


def make_project(root: Path) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "README.md").write_text("# Tide Sim\n\nA tiny tidal simulator.\n\n## Usage\nRun it.\n", encoding="utf-8")
    (root / "pyproject.toml").write_text('[project]\nname="tide-sim"\nversion="0.1"\ndependencies=["numpy>=1.0"]\n',
                                         encoding="utf-8")
    (root / "src" / "sim.py").write_text('"""Core sim."""\ndef step(x):\n    return x + 1\n', encoding="utf-8")
    (root / ".env").write_text("API_KEY=not-a-real-secret\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-qm", "init"],
                   cwd=root, check=True)
    return root


@pytest.fixture()
def project(app, tmp_path: Path):
    root = make_project(tmp_path / "work" / "tide-sim")
    app.perms.grant(str(root), "content")
    pid = app.projects.register(str(root))
    app.projects.scan(pid)
    return pid, root


def mem(app, content="Prefers tea over coffee.", **kw):
    args = {"content": content, "kind": kw.pop("kind", "preference"), "origin": kw.pop("origin", "user_stated")}
    args.update(kw)
    r = app.call("create_memory", args, "test")
    assert r["ok"], r
    return r["data"]

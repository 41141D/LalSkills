"""Paths, permissions, shared rate limits and the Phase A/B race (§8.4-8.5, §10, §11.1.1)."""

from __future__ import annotations

import multiprocessing as mp
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from lallite.core import evidence as ev
from lallite.core.app import LalLite
from lallite.core.errors import LalLiteError
from lallite.core.security import canonical, check_rel_path, refused_root

from .conftest import make_project


@pytest.mark.parametrize("bad", ["", "a\0b", "\\\\?\\C:\\x", "\\\\server\\share", "//server/share", "x" * 5000])
def test_canonical_rejects(bad):
    with pytest.raises(LalLiteError) as e:
        canonical(bad)
    assert e.value.code == "INVALID_INPUT"


@pytest.mark.parametrize("bad", ["/etc/passwd", "../x", "a/../b", "a//b", "./a", "a\\b", "C:x", "a\x01"])
def test_rel_path_rejects(bad):
    with pytest.raises(LalLiteError):
        check_rel_path(bad)


def test_refused_roots(tmp_path):
    assert refused_root("/", tmp_path) == "filesystem root"
    assert refused_root(os.path.realpath(Path.home()), tmp_path) == "home directory"
    assert refused_root(str(tmp_path), tmp_path) == "LalLite data directory"
    if os.name != "nt":
        assert refused_root("/etc", tmp_path) == "system directory"


def test_agent_request_creates_pending_only_and_is_idempotent(app, tmp_path):
    root = tmp_path / "work" / "p"
    root.mkdir(parents=True)
    r1 = app.call("request_workspace_authorization", {"path": str(root), "scope": "content", "reason": "read docs"},
                  "a1")
    r2 = app.call("request_workspace_authorization", {"path": str(root), "scope": "content", "reason": "again"},
                  "a2")
    assert r1["data"]["status"] == "pending" and r2["data"]["request_id"] == r1["data"]["request_id"]
    assert r2["data"]["existing"] is True
    assert app.perms.grant_for(os.path.realpath(root)) is None            # nothing granted by an agent
    app.perms.deny(r1["data"]["request_id"])
    r3 = app.call("request_workspace_authorization", {"path": str(root), "scope": "content", "reason": "pls"}, "a1")
    assert r3["data"]["status"] == "denied"                                 # cooldown


def test_pending_caps(app, tmp_path):
    for i in range(3):
        (tmp_path / f"d{i}").mkdir()
        assert app.call("request_workspace_authorization", {"path": str(tmp_path / f"d{i}"), "scope": "metadata",
                                                            "reason": "r"}, "same")["ok"]
    (tmp_path / "d9").mkdir()
    r = app.call("request_workspace_authorization", {"path": str(tmp_path / "d9"), "scope": "metadata",
                                                     "reason": "r"}, "same")
    assert r["error"]["code"] == "RATE_LIMITED" and r["error"]["details"]["scope"] == "pending_requests"


def test_mcp_layer_has_no_grant_path():
    src = Path(__file__).resolve().parents[2] / "src" / "lallite"
    for f in list((src / "mcp_server").glob("*.py")) + [src / "core" / "app.py"]:
        text = f.read_text(encoding="utf-8")
        assert ".grant(" not in text and "decided_by" not in text and "'granted'" not in text, f   # T-SEC-1


def test_revoke_hides_project_and_drops_content_index(app, project):
    pid, root = project
    assert app.call("search_project_files", {"query": "tidal", "mode": "content"}, "t")["data"]["items"]
    perm = app.store.one("SELECT permission_id FROM projects WHERE id=?", (pid,))[0]
    app.perms.revoke(perm)
    assert app.store.one("SELECT count(*) FROM file_fts_map")[0] == 0
    r = app.call("get_project_context", {"project_id": pid}, "t")
    assert r["error"]["code"] == "WORKSPACE_NOT_AUTHORIZED"


def test_metadata_scope_blocks_content(app, tmp_path):
    root = make_project(tmp_path / "w" / "m")
    app.perms.grant(str(root), "metadata")
    pid = app.projects.register(str(root))
    app.projects.scan(pid)
    assert app.call("search_project_files", {"query": "sim", "project_id": pid}, "t")["ok"]
    r = app.call("search_project_files", {"query": "tidal", "project_id": pid, "mode": "content"}, "t")
    assert r["error"]["code"] == "WORKSPACE_NOT_AUTHORIZED" and r["error"]["details"]["required_scope"] == "content"
    r = app.call("create_memory", {"content": "x", "kind": "fact", "origin": "agent_inferred", "confidence": 0.5,
                                   "evidence": [{"source_type": "file", "project_id": pid, "rel_path": "README.md",
                                                 "excerpt": "tidal"}]}, "t")
    assert r["error"]["code"] == "WORKSPACE_NOT_AUTHORIZED"
    r = app.call("create_memory", {"content": "Has a README.", "kind": "fact", "origin": "agent_inferred",
                                   "confidence": 0.5, "evidence": [{"source_type": "file", "project_id": pid,
                                                                    "rel_path": "README.md"}]}, "t")
    assert r["ok"], r


def test_symlink_escape_not_indexed_or_readable(app, tmp_path):
    if os.name == "nt":
        pytest.skip("symlinks need privileges on Windows")
    root = make_project(tmp_path / "w" / "s")
    outside = tmp_path / "outside.txt"
    outside.write_text("tidal secret outside\n", encoding="utf-8")
    (root / "link.txt").symlink_to(outside)
    app.perms.grant(str(root), "content")
    pid = app.projects.register(str(root))
    app.projects.scan(pid)
    assert not app.store.q("SELECT 1 FROM project_files WHERE rel_path='link.txt'")
    r = app.call("create_memory", {"content": "x", "kind": "fact", "origin": "agent_inferred", "confidence": 0.5,
                                   "evidence": [{"source_type": "file", "project_id": pid, "rel_path": "link.txt",
                                                 "excerpt": "secret"}]}, "t")
    assert not r["ok"]


def test_env_files_never_indexed_or_quoted(app, project):
    pid, root = project
    assert app.call("search_project_files", {"query": "API_KEY", "mode": "content"}, "t")["data"]["items"] == []
    r = app.call("create_memory", {"content": "x", "kind": "fact", "origin": "agent_inferred", "confidence": 0.5,
                                   "evidence": [{"source_type": "file", "project_id": pid, "rel_path": ".env",
                                                 "excerpt": "API_KEY"}]}, "t")
    assert not r["ok"]


# ---------------------------------------------------------------- Phase A/B race (T-RACE)
def _file_ev(pid):
    return {"content": "Targets numpy.", "kind": "fact", "origin": "agent_inferred", "confidence": 0.8,
            "evidence": [{"source_type": "file", "project_id": pid, "rel_path": "pyproject.toml",
                          "excerpt": "numpy>=1.0"}]}


def _revoke_in_other_process(data_dir: str, perm: str, action: str) -> None:
    a = LalLite(data_dir)
    if action == "revoke":
        a.perms.revoke(perm)
    elif action == "downgrade":
        with a.store.write() as c:
            c.execute("UPDATE permissions SET scope='metadata', version=version+1 WHERE id=?", (perm,))
    elif action == "exclude":
        a.perms.set_exclusions(perm, ["pyproject.toml"])
    elif action == "archive":
        with a.store.write() as c:
            c.execute("UPDATE projects SET status='archived', version=version+1")
    a.close()


@pytest.mark.parametrize("action,reason", [("revoke", "permission_changed"), ("downgrade", "permission_changed"),
                                           ("exclude", "permission_changed"), ("archive", "project_changed")])
def test_race_change_between_validation_and_commit(app, project, action, reason):
    pid, _ = project
    perm = app.store.one("SELECT permission_id FROM projects WHERE id=?", (pid,))[0]
    counts = {t: app.store.one(f"SELECT count(*) FROM {t}")[0] for t in
              ("memories", "evidence", "evidence_links", "entities", "relationships")}
    ctx = mp.get_context("spawn")

    def hook():
        proc = ctx.Process(target=_revoke_in_other_process, args=(str(app.store.data_dir), perm, action))
        proc.start()
        proc.join(60)
        assert proc.exitcode == 0

    ev._after_validation_hook = hook
    try:
        r = app.call("create_memory", _file_ev(pid), "t")
    finally:
        ev._after_validation_hook = None
    assert not r["ok"] and r["error"]["code"] == "AUTHORIZATION_CHANGED", r
    assert r["error"]["details"]["reason"] == reason
    for t, n in counts.items():
        assert app.store.one(f"SELECT count(*) FROM {t}")[0] == n, t
    denied = app.store.one("SELECT count(*) FROM audit_log WHERE outcome='denied' AND details_json LIKE "
                           "'%AUTHORIZATION_CHANGED%'")[0]
    assert denied == 1


def test_race_expiry_and_control(app, project):
    pid, _ = project
    r = app.call("create_memory", _file_ev(pid), "t")
    assert r["ok"] and r["data"]["memory"]["evidence"][0]["verification"] == "verified"
    perm = app.store.one("SELECT permission_id FROM projects WHERE id=?", (pid,))[0]
    future = "2099-01-01T00:00:00.000Z"
    with app.store.write() as c:
        c.execute("UPDATE permissions SET expires_at=? WHERE id=?", (future, perm))
    ev._after_validation_hook = lambda: app.store.clock.set(datetime(2100, 1, 1, tzinfo=timezone.utc))
    try:
        r = app.call("create_memory", {**_file_ev(pid), "content": "Second."}, "t")
    finally:
        ev._after_validation_hook = None
        app.store.clock.set(None)
    assert r["error"]["details"]["reason"] == "expired"


def test_binding_mismatch(app, project, tmp_path):
    pid, _ = project
    root2 = make_project(tmp_path / "w2" / "other")
    app.perms.grant(str(root2), "content")
    pid2 = app.projects.register(str(root2))
    app.projects.scan(pid2)
    prepared = ev.prepare(app.store, app.perms, _file_ev(pid)["evidence"], "agent_inferred")
    other_file = app.store.one("SELECT id FROM project_files WHERE project_id=?", (pid2,))[0]
    prepared[0].token.project_file_id = other_file
    with pytest.raises(LalLiteError) as e:
        with app.store.write() as c:
            ev.recheck(app.store, c, prepared)
    assert e.value.details["reason"] == "binding_mismatch"


# ---------------------------------------------------------------- shared rate limits
def _writer(data_dir: str, agent: str, n: int, q) -> None:
    a = LalLite(data_dir)
    ok = 0
    for i in range(n):
        r = a.call("create_memory", {"content": f"note {agent} {i} {os.getpid()}", "kind": "note",
                                     "origin": "user_stated"}, agent)
        ok += r["ok"]
    a.close()
    q.put(ok)


@pytest.mark.parametrize("agents,expected", [(["same"] * 4, 30), (["a", "b", "c", "d"], 60)])
def test_rate_limits_hold_across_processes(tmp_path, agents, expected):
    data = str(tmp_path / "d")
    LalLite(data).close()
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_writer, args=(data, ag, 25, q)) for ag in agents]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
    total = sum(q.get() for _ in procs)
    assert total == expected, total
    a = LalLite(data)
    assert a.store.one("SELECT count(*) FROM audit_log WHERE counts_toward_limit=1 AND outcome='ok'")[0] == expected
    a.close()


def _exporter(data_dir: str, agent: str, q) -> None:
    a = LalLite(data_dir)
    res = [a.call("export_user_model", {}, agent) for _ in range(3)]
    a.close()
    q.put([(r["ok"], r.get("error", {}).get("details", {}).get("scope")) for r in res])


def test_export_limit_across_processes(tmp_path):
    data = str(tmp_path / "d")
    LalLite(data).close()
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_exporter, args=(data, f"ag{i}", q)) for i in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
    results = [x for _ in procs for x in q.get()]
    assert sum(ok for ok, _ in results) == 5
    assert all(scope == "export_global" for ok, scope in results if not ok)


def test_export_retry_after_and_window(app):
    clock = app.store.clock
    t0 = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    for s in (0, 10, 20, 30, 40):
        clock.set(t0.replace(second=s))
        assert app.call("export_user_model", {}, "x")["ok"]
    clock.set(t0.replace(minute=1, second=40))
    r = app.call("export_user_model", {}, "x")
    assert r["error"]["details"]["retry_after_s"] == 3500
    clock.set(t0.replace(hour=13, second=0, microsecond=500000))
    assert app.call("export_user_model", {}, "x")["ok"]          # t0 row has left the half-open window
    assert app.call("export_user_model", {}, "cli-like")["ok"] is False   # 10/20/30/40 + new one = 5 in window
    clock.set(None)


def test_cli_exports_never_counted(app):
    from lallite.core.portability import export
    for _ in range(7):
        export(app.store, actor="cli")
    assert app.call("export_user_model", {}, "x")["ok"]

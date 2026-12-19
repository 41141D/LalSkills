"""Indexing, FTS identity map, renames, staleness, git, project reads (§6.7, §6.8, §8.3)."""

from __future__ import annotations

import os
import time

from .conftest import mem


def fts(app, q, pid=None):
    a = {"query": q, "mode": "content"}
    if pid:
        a["project_id"] = pid
    r = app.call("search_project_files", a, "t")
    assert r["ok"], r
    return r["data"]["items"]


def touch(path, text):
    path.write_text(text, encoding="utf-8")
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


def test_scan_indexes_and_maps_rowids(app, project):
    pid, _ = project
    rows = app.store.q("SELECT m.fts_rowid, f.rel_path FROM file_fts_map m JOIN project_files f ON "
                       "f.id=m.project_file_id")
    assert {r["rel_path"] for r in rows} == {"README.md", "pyproject.toml", "src/sim.py"}
    hit = fts(app, "tidal")[0]
    assert hit["rel_path"] == "README.md" and hit["external_content"]["trust"] == "external"


def test_rename_keeps_identity_and_rowid(app, project):
    pid, root = project
    before = app.store.one("SELECT f.id, m.fts_rowid FROM project_files f JOIN file_fts_map m ON "
                           "m.project_file_id=f.id WHERE rel_path='README.md'")
    m = mem(app, "Readme says tidal.", kind="fact", origin="agent_inferred", confidence=0.8,
            evidence=[{"source_type": "file", "project_id": pid, "rel_path": "README.md", "excerpt": "tidal"}])
    (root / "docs").mkdir()
    os.rename(root / "README.md", root / "docs" / "README.md")
    report = app.projects.scan(pid)
    assert report["renamed"] == 1
    after = app.store.one("SELECT f.id, m.fts_rowid, f.rel_path FROM project_files f JOIN file_fts_map m ON "
                          "m.project_file_id=f.id WHERE f.id=?", (before["id"],))
    assert after["fts_rowid"] == before["fts_rowid"] and after["rel_path"] == "docs/README.md"
    assert fts(app, "tidal")[0]["rel_path"] == "docs/README.md"
    e = app.memories.get(m["memory"]["id"])["evidence"][0]["file"]
    assert e["current_rel_path"] == "docs/README.md" and e["rel_path_at_capture"] == "README.md"
    snap = app.store.one("SELECT change_type, previous_rel_path FROM file_snapshots WHERE project_file_id=? "
                         "ORDER BY observed_at DESC LIMIT 1", (before["id"],))
    assert tuple(snap) == ("renamed", "README.md")


def test_ambiguous_rename_is_delete_plus_add(app, project):
    pid, root = project
    (root / "a.txt").write_text("same\n", encoding="utf-8")
    (root / "b.txt").write_text("same\n", encoding="utf-8")
    app.projects.scan(pid)
    os.remove(root / "a.txt")
    os.remove(root / "b.txt")
    (root / "c.txt").write_text("same\n", encoding="utf-8")
    (root / "d.txt").write_text("same\n", encoding="utf-8")
    r = app.projects.scan(pid)
    assert r["renamed"] == 0 and r["added"] == 2 and r["deleted"] == 2


def test_modify_gets_new_rowid_and_old_terms_vanish(app, project):
    pid, root = project
    old = app.store.one("SELECT m.fts_rowid FROM file_fts_map m JOIN project_files f ON f.id=m.project_file_id "
                        "WHERE rel_path='README.md'")[0]
    touch(root / "README.md", "# Ocean Sim\n\nNow about currents.\n")
    app.projects.scan(pid)
    new = app.store.one("SELECT m.fts_rowid FROM file_fts_map m JOIN project_files f ON f.id=m.project_file_id "
                        "WHERE rel_path='README.md'")[0]
    assert new > old and fts(app, "tidal") == [] and fts(app, "currents")


def test_delete_removes_hits(app, project):
    pid, root = project
    os.remove(root / "README.md")
    assert app.projects.scan(pid)["deleted"] == 1
    assert fts(app, "tidal") == []
    assert app.store.one("SELECT status FROM project_files WHERE rel_path='README.md'")[0] == "deleted"


def test_vacuum_preserves_mapping(app, project):
    mem(app, "Memory about tidal things.", kind="note")
    app.store.conn.execute("VACUUM")
    assert fts(app, "tidal")[0]["rel_path"] == "README.md"
    assert app.call("search_memories", {"query": "tidal"}, "t")["data"]["items"]


def test_stale_file_returns_no_snippet(app, project):
    pid, root = project
    with open(root / "README.md", "a", encoding="utf-8") as fh:
        fh.write("extra tidal line\n")
    hit = fts(app, "tidal")[0]
    assert hit.get("stale") is True and "external_content" not in hit


def test_backup_restore_repairs_index(app, project):
    pid, root = project
    backup = app.store.backup()
    os.remove(root / "README.md")
    app.projects.scan(pid)
    app.store.restore(backup)
    assert app.store.one("SELECT count(*) FROM observer_state WHERE needs_rescan=1")[0] >= 1
    app.projects.scan(pid)
    assert fts(app, "tidal") == []


def test_compact_rebuilds_from_authorized_files(app, project):
    pid, _ = project
    assert app.projects.compact_index()["rebuilt"] == 3
    assert fts(app, "tidal")


def test_project_reads(app, project):
    pid, _ = project
    lst = app.call("list_projects", {}, "t")["data"]["items"]
    assert lst[0]["root_name"] == "tide-sim" and lst[0]["file_count"] == 4
    ctx = app.call("get_project_context", {"project_id": pid}, "t")["data"]
    assert ctx["manifests"][0]["name"] == "tide-sim" and ctx["description"].startswith("A tiny")
    assert ctx["recent_commits"][0]["summary"] == "init" and "files" not in ctx
    full = app.call("get_project_context", {"project_id": pid, "detail": "full"}, "t")["data"]
    assert any(f["rel_path"] == "src/sim.py" and f["extract"]["symbols"] == ["step"] for f in full["files"])
    hist = app.call("get_project_history", {"project_id": pid}, "t")["data"]["events"]
    assert {e["kind"] for e in hist} >= {"commit", "file_change"}
    ch = app.call("get_recent_project_changes", {}, "t")["data"]
    assert ch["changes"] and ch["observer_running"] is False
    assert app.call("search_project_files", {"query": "sim", "path_glob": "src/*"}, "t")["data"]["items"]


def test_gitignored_files_skipped(app, project):
    pid, root = project
    (root / ".gitignore").write_text("secret.txt\n", encoding="utf-8")
    (root / "secret.txt").write_text("tidal hidden\n", encoding="utf-8")
    app.projects.scan(pid)
    assert not app.store.q("SELECT 1 FROM project_files WHERE rel_path='secret.txt'")


def test_profile_projection(app, project):
    mem(app, "Prefers concise answers.", key="pref.len")
    mem(app, "Ship v1 by June.", kind="goal")
    mem(app, "Has a sensitive constraint.", kind="constraint", sensitivity="sensitive")
    p = app.call("get_user_profile", {}, "t")["data"]
    assert p["preferences"][0]["content"] == "Prefers concise answers."
    assert p["goals"] and p["constraints"] == []                      # sensitive omitted by default
    assert p["projects"][0]["name"] == "tide-sim"
    p2 = app.call("get_user_profile", {"sections": ["constraints"]}, "t")["data"]
    assert p2["constraints"]

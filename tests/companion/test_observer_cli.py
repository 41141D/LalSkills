"""Observer behaviour and CLI safety (§9, §10.2, §12.3)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from lallite.cli.main import main
from lallite.observer import runner
from lallite.observer.runner import Observer, lock_held

SRC = Path(__file__).resolve().parents[2] / "src"


def wait_for(pred, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.2)
    return False


def test_observer_tracks_changes_renames_pause_and_revoke(app, project, monkeypatch):
    monkeypatch.setattr(runner, "QUIET_S", 0.3)
    monkeypatch.setattr(runner, "CONTROL_S", 0.3)
    pid, root = project
    obs = Observer(app.store.data_dir)
    t = threading.Thread(target=obs.run, kwargs={"max_seconds": 40}, daemon=True)
    t.start()
    try:
        assert wait_for(lambda: app.observer_status()["running"])
        assert lock_held(app.store.data_dir)
        assert Observer(app.store.data_dir).run(max_seconds=1) == 1          # single instance
        (root / "notes.md").write_text("# Notes\nseaweed findings\n", encoding="utf-8")
        q = lambda s: app.store.one("SELECT status, rel_path FROM project_files WHERE rel_path=?", (s,))  # noqa
        assert wait_for(lambda: q("notes.md") is not None)
        fid = app.store.one("SELECT id FROM project_files WHERE rel_path='notes.md'")[0]
        os.rename(root / "notes.md", root / "notes2.md")
        assert wait_for(lambda: app.store.one("SELECT rel_path FROM project_files WHERE id=?", (fid,))[0] ==
                        "notes2.md")
        assert app.call("pause_observer", {"minutes": 5}, "t")["ok"]
        assert wait_for(lambda: app.observer_status()["paused_until"] is not None)
        (root / "while_paused.md").write_text("x\n", encoding="utf-8")
        time.sleep(1.5)
        assert q("while_paused.md") is None
        from lallite.observer import control
        control.resume(app.store)
        assert wait_for(lambda: q("while_paused.md") is not None)           # reconciled after resume
        perm = app.store.one("SELECT permission_id FROM projects WHERE id=?", (pid,))[0]
        app.perms.revoke(perm)
        assert wait_for(lambda: not obs.watches)
        assert not app.store.q("SELECT 1 FROM memories") and not app.store.q(
            "SELECT 1 FROM evidence WHERE source_type NOT IN ('cli')")      # observer creates no memories/evidence
    finally:
        from lallite.observer import control
        control.request_stop(app.store)
        t.join(15)
    assert not t.is_alive()
    assert not lock_held(app.store.data_dir)


def test_cli_destructive_commands_need_confirmation(tmp_path, capsys):
    d = str(tmp_path / "d")
    assert main(["--data-dir", d, "memory", "add", "Unique note", "--kind", "note"]) == 0
    mid = __import__("json").loads(capsys.readouterr().out)["id"]
    assert main(["--data-dir", d, "memory", "delete", mid]) == 0
    try:
        main(["--data-dir", d, "purge", "memory", mid])
        raise AssertionError("purge ran without confirmation")
    except SystemExit as e:
        assert "--confirm" in str(e)
    try:
        main(["--data-dir", d, "purge", "memory", mid, "--confirm", "purge 2 items"])
        raise AssertionError("wrong phrase accepted")
    except SystemExit:
        pass
    assert main(["--data-dir", d, "purge", "memory", mid, "--confirm", "purge 1 items"]) == 0
    try:
        main(["--data-dir", d, "workspace", "grant", str(tmp_path)])
        raise AssertionError("grant without --yes")
    except SystemExit as e:
        assert "--yes" in str(e)


def test_cli_entry_point_and_version():
    out = subprocess.run([sys.executable, "-m", "lallite", "--version"], capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(SRC)})
    assert out.stdout.strip() == "lallite 0.1.1"

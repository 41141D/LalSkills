"""Export/import, legacy import and purge all (§7.6, §12.3.1, §13)."""

from __future__ import annotations

import json
import sqlite3

import pytest

from lallite.core import portability
from lallite.core.app import LalLite
from lallite.core.errors import LalLiteError

from .conftest import mem


def test_export_import_round_trip(app, tmp_path):
    a = mem(app, "Prefers tea.", key="d.c", value="tea")
    mem(app, "The user knows Sam.", kind="fact", entities=[{"new": {"type": "person", "name": "Sam"}}],
        relationship={"type": "knows", "source": "user", "target": {"entity_index": 0}})
    out = portability.export(app.store, actor="cli", dest=tmp_path / "x.jsonl")
    lines = (tmp_path / "x.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["record_type"] == "manifest"
    assert out["counts"]["memories"] == 2 and out["counts"]["relationships"] == 1
    other = LalLite(tmp_path / "other")
    plan = portability.import_jsonl(other.store, tmp_path / "x.jsonl", dry_run=True)
    assert plan["plan"]["new"] >= 5 and plan["plan"]["invalid_lines"] == 0
    res = portability.import_jsonl(other.store, tmp_path / "x.jsonl", dry_run=False)
    assert res["remapped"] == {}
    got = other.memories.get(a["memory"]["id"], agent=False)
    assert got["origin"] == "imported" and got["metadata"]["original_origin"] == "user_stated"
    assert got["evidence_count"] >= 1
    again = portability.import_jsonl(other.store, tmp_path / "x.jsonl", dry_run=False)
    assert again["already_imported"]
    assert other.store.integrity_ok()
    other.close()


def test_import_rejects_bad_file_and_reports_bad_lines(app, tmp_path):
    p = tmp_path / "bad.jsonl"
    p.write_text("not json\n", encoding="utf-8")
    with pytest.raises(LalLiteError):
        portability.import_jsonl(app.store, p, dry_run=True)
    p.write_text(json.dumps({"record_type": "manifest", "format": "lallite-export", "format_version": 1}) +
                 "\n{oops\n" + json.dumps({"record_type": "memory", "id": "bad"}) + "\n", encoding="utf-8")
    assert portability.import_jsonl(app.store, p, dry_run=True)["plan"]["invalid_lines"] == 2


def test_agent_import_is_dry_run_only(app, tmp_path):
    portability.export(app.store, actor="cli", dest=app.store.data_dir / "imports" / "a.jsonl")
    assert app.call("import_user_model", {"file_name": "a.jsonl"}, "t")["ok"]
    r = app.call("import_user_model", {"file_name": "a.jsonl", "dry_run": False}, "t")
    assert r["error"]["code"] == "PERMISSION_DENIED"
    assert app.call("import_user_model", {"file_name": "../x.jsonl"}, "t")["error"]["code"] == "INVALID_INPUT"


def _legacy(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE conversations(message_id INTEGER PRIMARY KEY AUTOINCREMENT, user_message TEXT, "
              "ai_message TEXT, date_added TEXT)")
    c.execute("CREATE TABLE LongTermMemory(memory_key TEXT, memory_value TEXT)")
    for k, v in [("favourite_color", "blue"), ("city", "Lisbon"), ("favourite_color", "green"),
                 ("Favourite_Color", "teal"), ("empty", ""), ("favourite_color", "green"), ("", "x")]:
        c.execute("INSERT INTO LongTermMemory VALUES (?,?)", (k, v))
    c.execute("INSERT INTO conversations(user_message, ai_message, date_added) VALUES ('hi','hello','2026-07-01')")
    c.commit()
    c.close()


def test_legacy_import(app, tmp_path):
    db = tmp_path / "legacy.db"
    _legacy(db)
    plan = portability.legacy_import(app.store, db, dry_run=True)
    assert plan["superseded"] == 2 and len(plan["skipped_rowids"]) == 2
    assert plan["possible_duplicates"] == [["favourite_color", "Favourite_Color"]]
    assert plan["conversations_not_imported"]["rows"] == 1
    portability.legacy_import(app.store, db, dry_run=False)
    rows = app.store.q("SELECT status, json_extract(metadata_json,'$.legacy_rowid') r FROM memories WHERE "
                       "json_extract(metadata_json,'$.legacy_key')='favourite_color' ORDER BY r")
    assert [r["status"] for r in rows] == ["superseded", "superseded", "active"]
    assert app.store.one("SELECT count(*) FROM memories WHERE origin='legacy_import'")[0] == 5
    assert portability.legacy_import(app.store, db, dry_run=False)["already_imported"]
    assert app.store.integrity_ok()


def test_purge_all(app, project):
    mem(app, "Unique-marker-zebra-42.", kind="note")
    with pytest.raises(LalLiteError):
        portability.purge_all(app.store, observer_running=True)
    portability.purge_all(app.store, observer_running=False)
    s = app.store
    assert s.one("SELECT count(*) FROM memories")[0] == 0 and s.one("SELECT count(*) FROM entities")[0] == 1
    assert s.one("SELECT count(*) FROM permissions")[0] == 1 and s.integrity_ok()
    s.close()
    assert b"Unique-marker-zebra-42" not in (s.data_dir / "lallite.db").read_bytes()

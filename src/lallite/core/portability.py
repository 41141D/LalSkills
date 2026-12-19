"""JSONL export/import, legacy LongTermMemory import, and `purge all`
(architecture §7.6, §8.4.1, §12.3.1, §13)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import evidence as ev
from .errors import LalLiteError, invalid
from .security import check_rate
from .store import Store
from .util import content_hash, dumps, is_id, new_id

FORMAT = "lallite-export"
FILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.jsonl$")
MEMORY_CONFIDENCE_CAP = 0.90


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ===================================================================== export
def export(store: Store, *, actor: str, include_deleted: bool = False, include_projects: bool = True,
           dest: Path | None = None) -> dict:
    """Write a deterministic JSONL export. Agents: reserve/complete protocol with the export limit."""
    agent = actor.startswith("agent:")
    if agent:
        try:
            with store.write() as c:
                check_rate(store, actor, c, export=True)
                store.audit(actor, "export.user_model.reserve", counts=True)
        except LalLiteError as exc:
            if exc.code == "RATE_LIMITED":
                with store.write():
                    store.audit(actor, "export.user_model.reserve", outcome="denied", scope=exc.details.get("scope"))
            raise
    stamp = store.clock.now().replace(":", "").replace("-", "").replace(".", "")
    name = f"lallite-export-{stamp}.jsonl"
    target = dest or store.data_dir / "exports" / name
    partial = target.with_suffix(".jsonl.partial")
    statuses = ("active", "superseded", "retracted", "deleted") if include_deleted else ("active", "superseded",
                                                                                           "retracted")
    try:
        store.conn.execute("BEGIN")                       # consistent read snapshot
        try:
            ph = ",".join("?" * len(statuses))
            ent_status = ("active", "merged", "deleted") if include_deleted else ("active", "merged")
            entities = store.q(f"SELECT * FROM entities WHERE status IN ({','.join('?' * len(ent_status))}) "
                               "ORDER BY id", ent_status)
            memories = store.q(f"SELECT * FROM memories WHERE status IN ({ph}) ORDER BY id", statuses)
            mem_ids = {m["id"] for m in memories}
            rels = [r for r in store.q("SELECT * FROM relationships WHERE status<>'purged' ORDER BY id")
                    if r["asserted_by_memory_id"] in mem_ids]
            targets = {("memory", i) for i in mem_ids} | {("entity", e["id"]) for e in entities} | \
                      {("relationship", r["id"]) for r in rels}
            links: dict[str, list] = {}
            for l in store.q("SELECT * FROM evidence_links ORDER BY evidence_id, target_type, target_id"):
                if (l["target_type"], l["target_id"]) in targets:
                    links.setdefault(l["evidence_id"], []).append({"target_type": l["target_type"],
                                                                   "target_id": l["target_id"]})
            evidence = [e for e in store.q("SELECT * FROM evidence ORDER BY id") if e["id"] in links]
            projects = store.q("SELECT * FROM projects WHERE status='active' ORDER BY id") if include_projects else []
            mem_ent = {}
            for r in store.q("SELECT * FROM memory_entities ORDER BY memory_id, entity_id"):
                mem_ent.setdefault(r["memory_id"], []).append({"id": r["entity_id"], "role": r["role"]})
        finally:
            store.conn.execute("COMMIT")
        counts = {"entities": len(entities), "memories": len(memories), "relationships": len(rels),
                  "evidence": len(evidence), "projects": len(projects)}
        with open(partial, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(dumps({"record_type": "manifest", "format": FORMAT, "format_version": 1,
                            "schema_version": store.schema_version(), "exported_at": store.clock.now(),
                            "lallite_version": __import__("lallite").__version__,
                            "includes_deleted": include_deleted, "counts": counts}) + "\n")
            for e in entities:
                fh.write(dumps({"record_type": "entity", "id": e["id"], "type": e["type"], "name": e["name"],
                                "aliases": json.loads(e["aliases_json"]), "attributes": json.loads(e["attributes_json"]),
                                "origin": e["origin"], "confidence": e["confidence"], "status": e["status"],
                                "merged_into_id": e["merged_into_id"], "created_at": e["created_at"],
                                "updated_at": e["updated_at"]}) + "\n")
            for m in memories:
                fh.write(dumps({"record_type": "memory", "id": m["id"], "kind": m["kind"], "subject_id": m["subject_id"],
                                "project_id": m["project_id"] if include_projects else None, "content": m["content"],
                                "key": m["key"],
                                "value": json.loads(m["value_json"]) if m["value_json"] is not None else None,
                                "origin": m["origin"], "confidence": m["confidence"], "sensitivity": m["sensitivity"],
                                "status": m["status"], "supersedes_id": m["supersedes_id"],
                                "superseded_by_id": m["superseded_by_id"], "valid_from": m["valid_from"],
                                "valid_to": m["valid_to"], "entities": mem_ent.get(m["id"], []),
                                "created_at": m["created_at"], "updated_at": m["updated_at"],
                                "metadata": json.loads(m["metadata_json"])}) + "\n")
            for r in rels:
                fh.write(dumps({"record_type": "relationship", "id": r["id"], "source_id": r["source_id"],
                                "target_id": r["target_id"], "type": r["type"],
                                "attributes": json.loads(r["attributes_json"]), "origin": r["origin"],
                                "confidence": r["confidence"], "status": r["status"],
                                "asserted_by_memory_id": r["asserted_by_memory_id"], "supersedes_id": r["supersedes_id"],
                                "valid_from": r["valid_from"], "valid_to": r["valid_to"],
                                "created_at": r["created_at"], "updated_at": r["updated_at"]}) + "\n")
            for e in evidence:
                rec = {"record_type": "evidence", "id": e["id"], "source_type": e["source_type"], "status": e["status"],
                       "observed_at": e["observed_at"], "links": links[e["id"]]}
                if e["status"] == "active":
                    rec.update(trust=e["trust"], verification=e["verification"], excerpt=e["excerpt"], url=e["url"],
                               commit_sha=e["commit_sha"], source_ref=e["source_ref"],
                               rel_path_at_capture=e["rel_path_at_capture"],
                               file_hash_at_capture=e["file_hash_at_capture"],
                               project_id=e["project_id"] if include_projects else None)
                fh.write(dumps(rec) + "\n")
            for p in projects:
                fh.write(dumps({"record_type": "project", "id": p["id"], "name": p["name"], "vcs": p["vcs"],
                                "file_count": store.one("SELECT count(*) FROM project_files WHERE project_id=? AND "
                                                        "status='present'", (p["id"],))[0]}) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(partial, target)
    except Exception as exc:
        partial.unlink(missing_ok=True)
        if agent:
            with store.write():
                store.audit(actor, "export.user_model.failed", outcome="error", error=type(exc).__name__)
        raise
    if agent:
        with store.write():
            store.audit(actor, "export.user_model.complete", file=target.name)
    else:
        with store.write():
            store.audit(actor, "export.user_model", file=target.name)
    return {"file_name": target.name, "path_hint": f"<data dir>/exports/{target.name}" if dest is None else str(target),
            "counts": counts, "sha256": _sha_file(target)}


# ===================================================================== import
def _validate_record(rec: dict) -> str | None:
    rt = rec.get("record_type")
    if rt == "entity":
        ok = (rec.get("id") == "ent_user" or is_id(rec.get("id"), "ent")) and isinstance(rec.get("type"), str)
    elif rt == "memory":
        ok = (is_id(rec.get("id"), "mem") and isinstance(rec.get("content"), str) and 1 <= len(rec["content"]) <= 2000
              and rec.get("kind") in ("fact", "preference", "goal", "constraint", "event", "note")
              and isinstance(rec.get("confidence"), (int, float)) and 0 <= rec["confidence"] <= 1)
    elif rt == "relationship":
        ok = is_id(rec.get("id"), "rel") and is_id(rec.get("asserted_by_memory_id"), "mem")
    elif rt == "evidence":
        ok = is_id(rec.get("id"), "evd") and isinstance(rec.get("links"), list) and bool(rec["links"])
    elif rt == "project":
        ok = True
    else:
        return "unknown record_type"
    return None if ok else f"invalid {rt}"


def import_jsonl(store: Store, path: Path, *, dry_run: bool, actor: str = "cli") -> dict:
    """Import a LalLite export. IDs kept; identical records skipped; conflicting ids re-keyed (§7.6)."""
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    lines = data.decode("utf-8").splitlines()
    if not lines:
        raise invalid("file", "empty file")
    try:
        manifest = json.loads(lines[0])
    except json.JSONDecodeError:
        raise invalid("file", "first line is not a manifest") from None
    if manifest.get("record_type") != "manifest" or manifest.get("format") != FORMAT or \
            manifest.get("format_version") != 1:
        raise invalid("file", "not a lallite-export v1 file")
    records, invalid_lines = [], []
    for n, line in enumerate(lines[1:], 2):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            invalid_lines.append({"line": n, "reason": "bad JSON"})
            continue
        err = _validate_record(rec) if isinstance(rec, dict) else "not an object"
        if err:
            invalid_lines.append({"line": n, "reason": err})
        else:
            records.append(rec)
    plan = {"new": 0, "identical_skipped": 0, "id_conflicts": 0, "would_supersede": 0,
            "invalid_lines": len(invalid_lines)}
    done = store.one("SELECT id FROM import_batches WHERE source_sha256=? AND status='completed'", (sha,))
    for rec in records:
        if rec["record_type"] == "project":
            continue
        table = {"entity": "entities", "memory": "memories", "relationship": "relationships",
                 "evidence": "evidence"}[rec["record_type"]]
        row = store.one(f"SELECT * FROM {table} WHERE id=?", (rec["id"],))
        if row is None:
            plan["new"] += 1
        elif rec["record_type"] == "memory" and row["content_hash"] != content_hash(rec["content"]):
            plan["id_conflicts"] += 1
        else:
            plan["identical_skipped"] += 1
    if dry_run:
        return {"plan": plan, "invalid": invalid_lines[:50], "already_imported": bool(done)}
    if done:
        return {"plan": plan, "already_imported": True, "batch_id": done["id"]}
    batch = new_id("imp")
    now = store.clock.now()
    remap: dict[str, str] = {}
    try:
        with store.write() as c:
            c.execute("PRAGMA defer_foreign_keys = ON")
            c.execute("INSERT INTO import_batches VALUES (?,?,?,?,?,?,?,?)",
                      (batch, "jsonl", sha, path.name, now, None, "running", None))
            ents = [r for r in records if r["record_type"] == "entity"]
            for r in ents:
                if c.execute("SELECT 1 FROM entities WHERE id=?", (r["id"],)).fetchone():
                    continue
                c.execute("INSERT INTO entities(id,type,name,aliases_json,attributes_json,origin,confidence,status,"
                          "merged_into_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (r["id"], r["type"], r.get("name"), json.dumps(r.get("aliases", [])),
                           json.dumps(r.get("attributes", {})), "imported", r.get("confidence", 1.0),
                           r.get("status", "active") if r.get("status") in ("active", "merged") else "active",
                           None, r.get("created_at", now), now))
            ent_ids = {r["id"] for r in ents}
            for r in ents:
                if r.get("merged_into_id") and r["merged_into_id"] in ent_ids:
                    c.execute("UPDATE entities SET merged_into_id=? WHERE id=?", (r["merged_into_id"], r["id"]))
                elif r.get("status") == "merged":
                    c.execute("UPDATE entities SET merged_into_id=NULL WHERE id=?", (r["id"],))
            for r in [r for r in records if r["record_type"] == "memory"]:
                existing = c.execute("SELECT content_hash FROM memories WHERE id=?", (r["id"],)).fetchone()
                mid = r["id"]
                if existing:
                    if existing[0] == content_hash(r["content"]):
                        continue
                    mid = new_id("mem")
                    remap[r["id"]] = mid
                subject = r.get("subject_id") or "ent_user"
                if not c.execute("SELECT 1 FROM entities WHERE id=?", (subject,)).fetchone():
                    subject = "ent_user"
                status = r.get("status") if r.get("status") in ("active", "superseded", "retracted") else "active"
                meta = dict(r.get("metadata") or {}, original_origin=r.get("origin"), import_batch_id=batch)
                c.execute("INSERT INTO memories(id,kind,subject_id,content,key,value_json,content_hash,origin,"
                          "confidence,sensitivity,status,valid_from,valid_to,created_at,updated_at,metadata_json) "
                          "VALUES (?,?,?,?,?,?,?,'imported',?,?,?,?,?,?,?,?)",
                          (mid, r["kind"], subject, r["content"], r.get("key"),
                           dumps(r["value"]) if r.get("value") is not None else None, content_hash(r["content"]),
                           r["confidence"], r.get("sensitivity", "normal"), status, r.get("valid_from"),
                           r.get("valid_to"), r.get("created_at", now), now, dumps(meta)))
                seq = c.execute("SELECT seq FROM memories WHERE id=?", (mid,)).fetchone()[0]
                if store.fts_available and status != "deleted":
                    c.execute("INSERT INTO memories_fts(rowid, content, key) VALUES (?,?,?)",
                              (seq, r["content"], r.get("key") or ""))
                for e in r.get("entities", []):
                    if c.execute("SELECT 1 FROM entities WHERE id=?", (e.get("id"),)).fetchone():
                        c.execute("INSERT OR IGNORE INTO memory_entities VALUES (?,?,?)",
                                  (mid, e["id"], e.get("role", "mentions")))
            mems = {r["id"]: remap.get(r["id"], r["id"]) for r in records if r["record_type"] == "memory"}
            for r in [r for r in records if r["record_type"] == "memory"]:
                mid = mems[r["id"]]
                for col in ("supersedes_id", "superseded_by_id"):
                    ref = r.get(col)
                    if ref and c.execute("SELECT 1 FROM memories WHERE id=?", (mems.get(ref, ref),)).fetchone():
                        c.execute(f"UPDATE memories SET {col}=? WHERE id=?", (mems.get(ref, ref), mid))
            for r in [r for r in records if r["record_type"] == "relationship"]:
                mid = mems.get(r["asserted_by_memory_id"])
                if not mid or c.execute("SELECT 1 FROM relationships WHERE id=?", (r["id"],)).fetchone():
                    continue
                if not all(c.execute("SELECT 1 FROM entities WHERE id=?", (x,)).fetchone()
                           for x in (r["source_id"], r["target_id"])):
                    continue
                mstatus = c.execute("SELECT status FROM memories WHERE id=?", (mid,)).fetchone()[0]
                c.execute("INSERT INTO relationships(id,source_id,target_id,type,attributes_json,origin,confidence,"
                          "status,asserted_by_memory_id,created_at,updated_at) VALUES (?,?,?,?,?,'imported',?,?,?,?,?)",
                          (r["id"], r["source_id"], r["target_id"], r["type"], dumps(r.get("attributes", {})),
                           r.get("confidence", 1.0), mstatus, mid, r.get("created_at", now), now))
            for r in [r for r in records if r["record_type"] == "evidence"]:
                if not c.execute("SELECT 1 FROM evidence WHERE id=?", (r["id"],)).fetchone():
                    trust = r.get("trust") if r.get("trust") in ("user", "agent", "external") else "agent"
                    st = r.get("source_type") if r.get("source_type") in (
                        "conversation", "file", "git_commit", "web", "legacy_import", "memory_file", "cli") else "import"
                    if r.get("status") == "purged":
                        c.execute("INSERT INTO evidence(id,source_type,trust,verification,status,observed_at,"
                                  "created_at,purged_at) VALUES (?,?,?,?,'purged',?,?,?)",
                                  (r["id"], st, trust, "unverified", r.get("observed_at", now), now, now))
                    else:
                        c.execute("INSERT INTO evidence(id,source_type,trust,verification,status,excerpt,url,"
                                  "commit_sha,source_ref,rel_path_at_capture,file_hash_at_capture,observed_at,"
                                  "created_at) VALUES (?,?,?,?,'active',?,?,?,?,?,?,?,?)",
                                  (r["id"], st if st != "file" or r.get("rel_path_at_capture") else "import", trust,
                                   "unverified", r.get("excerpt"), r.get("url"), r.get("commit_sha"),
                                   r.get("source_ref") or f"import:{batch}", r.get("rel_path_at_capture"),
                                   r.get("file_hash_at_capture"), r.get("observed_at", now), now))
                for l in r["links"]:
                    tid = mems.get(l["target_id"], l["target_id"]) if l["target_type"] == "memory" else l["target_id"]
                    table = {"memory": "memories", "entity": "entities", "relationship": "relationships"}.get(
                        l["target_type"])
                    if table and c.execute(f"SELECT 1 FROM {table} WHERE id=?", (tid,)).fetchone():
                        c.execute("INSERT OR IGNORE INTO evidence_links VALUES (?,?,?,?)",
                                  (r["id"], l["target_type"], tid, now))
            # I-EVD-1: anything imported without evidence gets an import evidence row
            orphan_targets = []
            for table, ttype in (("memories", "memory"), ("entities", "entity"), ("relationships", "relationship")):
                for row in c.execute(f"SELECT id FROM {table} WHERE status<>'purged' AND id<>'ent_user' AND id NOT IN "
                                     f"(SELECT target_id FROM evidence_links WHERE target_type=?)", (ttype,)):
                    orphan_targets.append((ttype, row[0]))
            if orphan_targets:
                ids = ev.insert(store, c, [ev.PreparedEvidence("import", trust="agent", source_ref=batch)], None)
                for ttype, tid in orphan_targets:
                    ev.link(store, c, ids, ttype, tid)
            fk = c.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                raise LalLiteError("STORAGE_ERROR", "import would break references", rows=len(fk))
            c.execute("UPDATE import_batches SET status='completed', finished_at=?, report_json=? WHERE id=?",
                      (store.clock.now(), dumps({**plan, "remapped": remap}), batch))
            store.audit(actor, "import.jsonl", target_type="import", target_id=batch, **plan)
    except LalLiteError:
        raise
    except Exception as exc:
        raise LalLiteError("STORAGE_ERROR", f"import failed and was rolled back: {exc}") from exc
    return {"batch_id": batch, "plan": plan, "remapped": remap}


# ===================================================================== legacy (§13)
def _slug(key: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "_", key.strip().lower()).strip("_")
    return s or "key"


def legacy_import(store: Store, db_path: Path, *, dry_run: bool) -> dict:
    sha = _sha_file(db_path)
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='LongTermMemory'").fetchone():
            raise invalid("db", "no LongTermMemory table in this database")
        rows = src.execute("SELECT rowid, memory_key, memory_value FROM LongTermMemory ORDER BY rowid").fetchall()
        conv = None
        if src.execute("SELECT 1 FROM sqlite_master WHERE name='conversations'").fetchone():
            conv = src.execute("SELECT count(*), min(date_added), max(date_added) FROM conversations").fetchone()
    finally:
        src.close()
    skipped, groups = [], {}
    for rowid, key, value in rows:
        k = (key or "").strip()
        v = (value or "").strip() if isinstance(value, str) else value
        if not k or v in (None, ""):
            skipped.append(rowid)
            continue
        groups.setdefault(k, []).append((rowid, k, v))
    lowered: dict[str, list[str]] = {}
    for k in groups:
        lowered.setdefault(k.lower(), []).append(k)
    report = {"rows": len(rows), "keys": len(groups), "active": len(groups),
              "superseded": sum(len(g) - 1 for g in groups.values()), "skipped_rowids": skipped,
              "possible_duplicates": [v for v in lowered.values() if len(v) > 1],
              "conversations_not_imported": {"rows": conv[0], "from": conv[1], "to": conv[2]} if conv else None,
              "rowid_order_note": "insertion order is taken from rowid; a VACUUM of the legacy database could "
                                  "have renumbered it"}
    done = store.one("SELECT id FROM import_batches WHERE source_sha256=? AND status='completed'", (sha,))
    if dry_run or done:
        return {**report, "already_imported": bool(done), "dry_run": dry_run}
    batch = new_id("imp")
    now = store.clock.now()
    with store.write() as c:
        c.execute("INSERT INTO import_batches VALUES (?,?,?,?,?,?,?,?)",
                  (batch, "legacy_sqlite", sha, db_path.name, now, None, "running", None))
        for key, items in groups.items():
            prev = None
            for i, (rowid, k, v) in enumerate(items):
                mid = new_id("mem")
                last = i == len(items) - 1
                content = f"{k}: {v}"[:2000]
                c.execute("INSERT INTO memories(id,kind,subject_id,content,key,value_json,content_hash,origin,"
                          "confidence,status,supersedes_id,created_at,updated_at,metadata_json) "
                          "VALUES (?,?,?,?,?,?,?,'legacy_import',0.8,?,?,?,?,?)",
                          (mid, "note", "ent_user", content, "legacy." + _slug(k), dumps(v), content_hash(content),
                           "active" if last else "superseded", prev, now, now,
                           dumps({"legacy_rowid": rowid, "legacy_key": k, "legacy_db_sha256": sha,
                                  "import_batch_id": batch})))
                if prev:
                    c.execute("UPDATE memories SET superseded_by_id=? WHERE id=?", (mid, prev))
                seq = c.execute("SELECT seq FROM memories WHERE id=?", (mid,)).fetchone()[0]
                if store.fts_available:
                    c.execute("INSERT INTO memories_fts(rowid, content, key) VALUES (?,?,?)",
                              (seq, content, "legacy." + _slug(k)))
                ids = ev.insert(store, c, [ev.PreparedEvidence("legacy_import", trust="user",
                                                               source_ref=f"LongTermMemory#rowid={rowid}")], None)
                ev.link(store, c, ids, "memory", mid)
                prev = mid
        c.execute("UPDATE import_batches SET status='completed', finished_at=?, report_json=? WHERE id=?",
                  (store.clock.now(), dumps(report), batch))
        store.audit("cli", "import.legacy", target_type="import", target_id=batch, rows=len(rows))
    return {**report, "batch_id": batch, "dry_run": False}


# ===================================================================== purge all (§12.3.1)
def purge_all(store: Store, *, observer_running: bool, include_permissions: bool = False) -> dict:
    if observer_running:
        raise LalLiteError("INVALID_STATE", "stop the observer first (lallite observer stop)")
    tables = ["memories", "entities", "relationships", "evidence", "projects", "project_files", "file_snapshots"]
    counts = {t: store.one(f"SELECT count(*) FROM {t}")[0] for t in tables}
    with store.write() as c:
        c.execute("PRAGMA defer_foreign_keys = ON")
        if store.fts_available:
            c.execute("INSERT INTO files_fts(files_fts) VALUES('delete-all')")
            c.execute("INSERT INTO memories_fts(memories_fts) VALUES('delete-all')")
        for stmt in ("DELETE FROM file_fts_map", "DELETE FROM file_snapshots", "DELETE FROM project_files",
                     "DELETE FROM memory_conflicts", "DELETE FROM memory_entities", "DELETE FROM evidence_links",
                     "DELETE FROM evidence", "DELETE FROM relationships",
                     "UPDATE memories SET supersedes_id=NULL, superseded_by_id=NULL", "DELETE FROM memories",
                     "DELETE FROM projects", "UPDATE entities SET merged_into_id=NULL",
                     "DELETE FROM entities WHERE id<>'ent_user'",
                     "UPDATE entities SET name='you', aliases_json='[]', attributes_json='{}' WHERE id='ent_user'",
                     "DELETE FROM import_batches", "UPDATE observer_state SET needs_rescan=1, last_error=NULL"):
            c.execute(stmt)
        if include_permissions:
            c.execute("DELETE FROM observer_state")
            c.execute("DELETE FROM permissions")
        store.audit("cli", "purge.all", **counts)
        if c.execute("PRAGMA foreign_key_check").fetchall():
            raise LalLiteError("STORAGE_ERROR", "integrity check failed; nothing was purged")
    store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    store.conn.execute("VACUUM")
    return counts

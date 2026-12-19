"""CLI-only entity operations: add, rename, alias, merge, delete (cascade), restore, purge
(architecture §6.9.4–6.9.5.1)."""

from __future__ import annotations

import json

from . import evidence as ev
from .errors import LalLiteError, invalid
from .memory import Memories
from .store import Store
from .util import is_id, new_id

ENTITY_TYPES = ("person", "organization", "place", "technology", "topic", "document", "project")


class Graph:
    def __init__(self, store: Store, memories: Memories) -> None:
        self.s = store
        self.m = memories

    def _entity(self, c, eid: str):
        row = c.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone() if (
            eid == "ent_user" or is_id(eid, "ent")) else None
        if row is None or row["status"] == "purged":
            raise LalLiteError("NOT_FOUND", "entity not found")
        return row

    def list(self, include_inactive: bool = False) -> list[dict]:
        sql = "SELECT * FROM entities" + ("" if include_inactive else " WHERE status='active'") + " ORDER BY type, name"
        return [dict(r) for r in self.s.q(sql)]

    def show(self, eid: str) -> dict:
        row = self._entity(self.s.conn, eid)
        out = dict(row)
        out["aliases"] = json.loads(row["aliases_json"])
        out["evidence"] = [ev.to_contract(self.s, e) for e in self.s.q(
            "SELECT e.* FROM evidence e JOIN evidence_links l ON l.evidence_id=e.id WHERE l.target_type='entity' "
            "AND l.target_id=?", (eid,))]
        return out

    def add(self, etype: str, name: str, aliases: list[str] | None = None) -> str:
        if etype not in ENTITY_TYPES or etype == "project":
            raise invalid("type", f"one of {', '.join(t for t in ENTITY_TYPES if t != 'project')}")
        if not name or len(name) > 200:
            raise invalid("name", "1-200 characters")
        now = self.s.clock.now()
        eid = new_id("ent")
        with self.s.write() as c:
            c.execute("INSERT INTO entities(id,type,name,aliases_json,origin,confidence,status,created_at,updated_at)"
                      " VALUES (?,?,?,?,'user_stated',1.0,'active',?,?)",
                      (eid, etype, name, json.dumps(aliases or []), now, now))
            ids = ev.insert(self.s, c, [ev.PreparedEvidence("cli", trust="user", verification="verified")], "cli")
            ev.link(self.s, c, ids, "entity", eid)
            self.s.audit("cli", "entity.add", target_type="entity", target_id=eid)
        return eid

    def rename(self, eid: str, name: str) -> None:
        with self.s.write() as c:
            row = self._active(c, eid)
            aliases = json.loads(row["aliases_json"])
            if row["name"] and row["name"] not in aliases:
                aliases.append(row["name"])
            c.execute("UPDATE entities SET name=?, aliases_json=?, updated_at=?, version=version+1 WHERE id=?",
                      (name, json.dumps(aliases), self.s.clock.now(), eid))
            self.s.audit("cli", "entity.rename", target_type="entity", target_id=eid)

    def alias(self, eid: str, add: list[str] = (), remove: list[str] = ()) -> None:
        with self.s.write() as c:
            row = self._active(c, eid)
            aliases = [a for a in json.loads(row["aliases_json"]) if a not in remove]
            aliases += [a for a in add if a not in aliases]
            c.execute("UPDATE entities SET aliases_json=?, updated_at=?, version=version+1 WHERE id=?",
                      (json.dumps(aliases), self.s.clock.now(), eid))
            self.s.audit("cli", "entity.alias", target_type="entity", target_id=eid)

    def _active(self, c, eid: str):
        row = self._entity(c, eid)
        if row["status"] != "active":
            raise LalLiteError("INVALID_STATE", f"entity is {row['status']}", status=row["status"])
        return row

    # ---- merge (§6.9.5) ----
    def merge(self, from_id: str, into_id: str) -> None:
        with self.s.write() as c:
            f, t = self._active(c, from_id), self._active(c, into_id)
            if "ent_user" in (from_id, into_id):
                raise LalLiteError("INVALID_STATE", "the user entity cannot be merged")
            if f["type"] != t["type"]:
                raise invalid("into", "entities must have the same type")
            between = c.execute("SELECT id FROM relationships WHERE status<>'purged' AND ((source_id=? AND target_id=?)"
                                " OR (source_id=? AND target_id=?))", (from_id, into_id, into_id, from_id)).fetchall()
            if between:
                raise LalLiteError("INVALID_STATE", "merge would create self-relationships",
                                   relationships=[r["id"] for r in between])
            if f["type"] == "project" and c.execute("SELECT 1 FROM projects WHERE entity_id=?", (from_id,)).fetchone() \
                    and c.execute("SELECT 1 FROM projects WHERE entity_id=?", (into_id,)).fetchone():
                raise LalLiteError("INVALID_STATE", "both entities are attached to projects")
            now = self.s.clock.now()
            c.execute("UPDATE memories SET subject_id=? WHERE subject_id=? AND status<>'purged'", (into_id, from_id))
            for r in c.execute("SELECT * FROM memory_entities WHERE entity_id=?", (from_id,)).fetchall():
                ex = c.execute("SELECT role FROM memory_entities WHERE memory_id=? AND entity_id=?",
                               (r["memory_id"], into_id)).fetchone()
                if ex is None:
                    c.execute("INSERT INTO memory_entities VALUES (?,?,?)", (r["memory_id"], into_id, r["role"]))
                elif r["role"] == "about":
                    c.execute("UPDATE memory_entities SET role='about' WHERE memory_id=? AND entity_id=?",
                              (r["memory_id"], into_id))
            c.execute("DELETE FROM memory_entities WHERE entity_id=?", (from_id,))
            c.execute("UPDATE relationships SET source_id=? WHERE source_id=? AND status<>'purged'", (into_id, from_id))
            c.execute("UPDATE relationships SET target_id=? WHERE target_id=? AND status<>'purged'", (into_id, from_id))
            c.execute("UPDATE projects SET entity_id=? WHERE entity_id=?", (into_id, from_id))
            aliases = json.loads(t["aliases_json"])
            for a in [f["name"]] + json.loads(f["aliases_json"]):
                if a and a not in aliases and a != t["name"]:
                    aliases.append(a)
            c.execute("UPDATE entities SET aliases_json=?, updated_at=?, version=version+1 WHERE id=?",
                      (json.dumps(aliases), now, into_id))
            ev.link(self.s, c, ev.linked_ids(c, "entity", from_id), "entity", into_id)
            c.execute("UPDATE entities SET merged_into_id=? WHERE merged_into_id=?", (into_id, from_id))
            c.execute("UPDATE entities SET status='merged', merged_into_id=?, updated_at=?, version=version+1 "
                      "WHERE id=?", (into_id, now, from_id))
            self.s.audit("cli", "entity.merge", target_type="entity", target_id=from_id, into=into_id)

    # ---- reference sets (§6.9.4.1) ----
    def reference_set(self, c, eid: str, statuses=("active", "superseded", "retracted")) -> dict[str, list[str]]:
        ph = ",".join("?" * len(statuses))
        subj = [r[0] for r in c.execute(f"SELECT id FROM memories WHERE subject_id=? AND status IN ({ph})",
                                        (eid, *statuses)).fetchall()]
        rel = [r[0] for r in c.execute(
            f"SELECT DISTINCT m.id FROM relationships r JOIN memories m ON m.id=r.asserted_by_memory_id "
            f"WHERE (r.source_id=? OR r.target_id=?) AND r.status<>'purged' AND m.status IN ({ph})",
            (eid, eid, *statuses)).fetchall()]
        return {"R-SUBJ": subj, "R-REL": [m for m in rel if m not in subj]}

    def delete_preview(self, eid: str) -> dict:
        refs = self.reference_set(self.s.conn, eid)
        subjects = {}
        for mid in refs["R-REL"]:
            s = self.s.one("SELECT subject_id FROM memories WHERE id=?", (mid,))[0]
            subjects[s] = subjects.get(s, 0) + 1
        return {**refs, "r_rel_subjects": subjects}

    def delete(self, eid: str, cascade: bool = False, expected: dict | None = None) -> dict:
        with self.s.write() as c:
            row = self._entity(c, eid)
            if eid == "ent_user" or row["status"] == "merged":
                raise LalLiteError("INVALID_STATE", "this entity cannot be deleted", status=row["status"])
            if row["status"] != "active":
                raise LalLiteError("INVALID_STATE", f"entity is {row['status']}", status=row["status"])
            refs = self.reference_set(c, eid)
            if expected is not None and {k: sorted(v) for k, v in refs.items()} != \
                    {k: sorted(v) for k, v in expected.items() if k in refs}:
                raise LalLiteError("INVALID_STATE", "references changed since the preview; run again")
            members = refs["R-SUBJ"] + refs["R-REL"]
            if members and not cascade:
                raise LalLiteError("INVALID_STATE", "entity is still referenced", **refs)
            batch = new_id("cas")
            for mid in members:
                cur = c.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
                self.m._soft_delete(c, cur, f"cli:cascade:{batch}", f"entity delete {eid}")
            c.execute("UPDATE entities SET status_before_delete=status, status='deleted', updated_at=?, "
                      "version=version+1 WHERE id=?", (self.s.clock.now(), eid))
            self.s.audit("cli", "entity.delete", target_type="entity", target_id=eid, cascade_batch=batch,
                         cascaded=len(members))
        return {"cascade_batch": batch, "deleted_memories": members}

    def restore(self, eid: str, with_cascade: bool = False) -> dict:
        restored, skipped = [], []
        with self.s.write() as c:
            row = self._entity(c, eid)
            if row["status"] != "deleted":
                raise LalLiteError("INVALID_STATE", f"entity is {row['status']}", status=row["status"])
            c.execute("UPDATE entities SET status=status_before_delete, status_before_delete=NULL, updated_at=?, "
                      "version=version+1 WHERE id=?", (self.s.clock.now(), eid))
            if with_cascade:
                audit = c.execute("SELECT details_json FROM audit_log WHERE action='entity.delete' AND target_id=? "
                                  "ORDER BY at DESC LIMIT 1", (eid,)).fetchone()
                batch = json.loads(audit[0]).get("cascade_batch") if audit else None
                for r in c.execute("SELECT * FROM memories WHERE deleted_by=?", (f"cli:cascade:{batch}",)).fetchall():
                    if r["status"] == "deleted":
                        self.m._restore_row(c, r)
                        restored.append(r["id"])
            self.s.audit("cli", "entity.restore", target_type="entity", target_id=eid, restored=len(restored))
        return {"restored_memories": restored, "skipped": skipped}

    def purge(self, eid: str, cascade: bool = False, include_merged: bool = False,
              strip_aliases: bool = False) -> dict:
        with self.s.write() as c:
            row = self._entity(c, eid)
            if eid == "ent_user":
                raise LalLiteError("INVALID_STATE", "the user entity cannot be purged")
            if row["status"] not in ("deleted", "merged"):
                raise LalLiteError("INVALID_STATE", "only deleted or merged entities can be purged",
                                   status=row["status"])
            merged_in = [r[0] for r in c.execute("SELECT id FROM entities WHERE merged_into_id=? AND status='merged'",
                                                 (eid,)).fetchall()]
            if merged_in and not include_merged:
                raise LalLiteError("INVALID_STATE", "other entities were merged into this one", merged=merged_in)
            purged_memories = []
            if row["status"] == "deleted":
                statuses = ("active", "superseded", "retracted", "deleted")
                refs = self.reference_set(c, eid, statuses)
                members = set(refs["R-SUBJ"] + refs["R-REL"]) | {r[0] for r in c.execute(
                    "SELECT m.id FROM memories m JOIN projects p ON p.id=m.project_id WHERE p.entity_id=? "
                    "AND m.status<>'purged'", (eid,)).fetchall()}
                live = [mid for mid in members if c.execute("SELECT status FROM memories WHERE id=?",
                                                            (mid,)).fetchone()[0] != "deleted"]
                if live:
                    raise LalLiteError("INVALID_STATE", "entity is referenced by memories that are not deleted",
                                       memories=live)
                if members and not cascade:
                    raise LalLiteError("INVALID_STATE", "deleted memories still reference it; use --cascade",
                                       memories=sorted(members))
                for mid in members:
                    self.m.purge_in_tx(c, mid)
                    purged_memories.append(mid)
            for mid_ent in merged_in:
                self._purge_entity_row(c, mid_ent, strip_aliases)
            self._purge_entity_row(c, eid, strip_aliases)
            self.s.audit("cli", "purge.entity", target_type="entity", target_id=eid, memories=len(purged_memories))
        return {"purged_memories": purged_memories, "purged_merged": merged_in}

    def _purge_entity_row(self, c, eid: str, strip_aliases: bool) -> None:
        row = c.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()
        if strip_aliases and row["status"] == "merged" and row["merged_into_id"]:
            into = c.execute("SELECT aliases_json FROM entities WHERE id=?", (row["merged_into_id"],)).fetchone()
            strip = {row["name"], *json.loads(row["aliases_json"])}
            kept = [a for a in json.loads(into[0]) if a not in strip]
            c.execute("UPDATE entities SET aliases_json=?, version=version+1 WHERE id=?",
                      (json.dumps(kept), row["merged_into_id"]))
        c.execute("DELETE FROM memory_entities WHERE entity_id=?", (eid,))
        ev.unlink_for_purge(self.s, c, "entity", eid)
        now = self.s.clock.now()
        c.execute("UPDATE entities SET name=NULL, aliases_json='[]', attributes_json='{}', merged_into_id=NULL, "
                  "status='purged', purged_at=?, updated_at=? WHERE id=?", (now, now, eid))

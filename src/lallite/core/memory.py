"""Memory lifecycle, consolidation (R1–R6), memory-anchored graph and purge
(architecture §6.9, §7.1, §8.3, §8.3.1, §11.2–11.3, §12)."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime
from typing import Any

from . import evidence as ev
from .errors import LalLiteError, invalid
from .secrets import refuse_secrets
from .security import Permissions, check_rate
from .store import Store
from .util import content_hash, dumps, is_id, jaccard, new_id, normalize

KINDS = ("fact", "preference", "goal", "constraint", "event", "note")
AGENT_ORIGINS = ("user_stated", "agent_inferred")
ALL_ORIGINS = ("user_stated", "agent_inferred", "observed", "imported", "legacy_import")
SEARCHABLE_STATUSES = ("active", "superseded", "retracted")
REL_TYPES = ("works_on", "member_of", "knows", "uses", "located_in", "part_of", "depends_on", "owns", "related_to")
AGENT_ENTITY_TYPES = ("person", "organization", "place", "technology", "topic", "document")
KEY_RE = re.compile(r"^[a-z0-9]+(\.[a-z0-9_-]+)*$")
CONTENT_FIELDS = ("content", "key", "value", "kind", "subject_id", "project_id", "relationship")
META_FIELDS = ("confidence", "valid_from", "valid_to", "sensitivity", "entities")
INFERRED_RANGE = (0.05, 0.90)
STATED_RANGE = (0.5, 1.0)
NEAR_DUP = 0.9


def _ts(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise invalid(field, "must be an ISO-8601 timestamp")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise invalid(field, "must be an ISO-8601 timestamp") from None
    from .util import fmt
    return fmt(dt) if dt.tzinfo else fmt(dt.replace(tzinfo=__import__("datetime").timezone.utc))


def _confidence(origin: str, value: Any, warnings: list[str]) -> float:
    if origin == "agent_inferred":
        if value is None:
            raise invalid("confidence", "required for agent_inferred memories")
        lo, hi = INFERRED_RANGE
    else:
        if value is None:
            return 1.0
        lo, hi = STATED_RANGE
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
        raise invalid("confidence", "must be a number between 0 and 1")
    clamped = min(max(float(value), lo), hi)
    if clamped != value:
        warnings.append(f"confidence clamped to {clamped} for {origin}")
    return clamped


class Memories:
    def __init__(self, store: Store, perms: Permissions) -> None:
        self.s = store
        self.perms = perms

    # ================================================================== reads
    def _row(self, mid: str):
        if not is_id(mid, "mem"):
            raise invalid("id", "invalid memory id")
        row = self.s.one("SELECT * FROM memories WHERE id=?", (mid,))
        if row is None or row["status"] == "purged":
            raise LalLiteError("NOT_FOUND", "memory not found")
        return row

    def contract(self, row, evidence_limit: int | None = None) -> dict:
        if row["status"] == "purged":
            return {"id": row["id"], "record_type": "memory", "status": "purged", "purged_at": row["purged_at"]}
        evid_rows = self.s.q("SELECT e.* FROM evidence e JOIN evidence_links l ON l.evidence_id=e.id "
                             "WHERE l.target_type='memory' AND l.target_id=? ORDER BY l.linked_at", (row["id"],))
        statuses = [e["status"] for e in evid_rows]
        prov = ("intact" if all(s == "active" for s in statuses) else
                "purged" if all(s == "purged" for s in statuses) else "partially_purged")
        if not statuses:
            prov = "intact"
        rel = self.s.one("SELECT id FROM relationships WHERE asserted_by_memory_id=? AND status<>'purged'",
                         (row["id"],))
        conflicts = self.s.q("SELECT id FROM memory_conflicts WHERE status='open' AND (memory_a_id=? OR memory_b_id=?)",
                             (row["id"], row["id"]))
        shown = evid_rows if evidence_limit is None else evid_rows[:evidence_limit]
        return {
            "id": row["id"], "record_type": "memory", "kind": row["kind"], "subject_id": row["subject_id"],
            "project_id": row["project_id"], "content": row["content"], "key": row["key"],
            "value": json.loads(row["value_json"]) if row["value_json"] is not None else None,
            "origin": row["origin"], "confidence": row["confidence"], "sensitivity": row["sensitivity"],
            "status": row["status"], "supersedes_id": row["supersedes_id"],
            "superseded_by_id": row["superseded_by_id"], "valid_from": row["valid_from"], "valid_to": row["valid_to"],
            "retraction": ({"at": row["retracted_at"], "by": row["retracted_by"], "reason": row["retracted_reason"]}
                           if row["status"] == "retracted" else None),
            "entities": [{"id": r["entity_id"], "role": r["role"]} for r in
                         self.s.q("SELECT entity_id, role FROM memory_entities WHERE memory_id=?", (row["id"],))],
            "relationship_id": rel["id"] if rel else None,
            "evidence": [ev.to_contract(self.s, e) for e in shown], "evidence_count": len(evid_rows),
            "provenance_state": prov, "open_conflicts": [c["id"] for c in conflicts],
            "agent_id": row["agent_id"], "created_at": row["created_at"], "updated_at": row["updated_at"],
            "version": row["version"], "metadata": json.loads(row["metadata_json"]),
        }

    def get(self, mid: str, *, agent: bool = True) -> dict:
        row = self._row(mid)
        if agent and row["status"] == "deleted":
            raise LalLiteError("NOT_FOUND", "memory not found")
        return self.contract(row)

    def search(self, args: dict, *, agent: bool = True) -> dict:
        allowed = {"query", "kinds", "origins", "statuses", "project_id", "entity_id", "key_prefix", "limit",
                   "cursor"}
        unknown = set(args) - allowed
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        query = args.get("query")
        if query is not None and (not isinstance(query, str) or len(query) > 500):
            raise invalid("query", "must be a string of at most 500 characters")
        statuses = args.get("statuses") or ["active"]
        permitted = SEARCHABLE_STATUSES if agent else SEARCHABLE_STATUSES + ("deleted",)
        if not isinstance(statuses, list) or any(s not in permitted for s in statuses):
            raise invalid("statuses", f"allowed: {', '.join(permitted)}")
        for name, values, universe in (("kinds", args.get("kinds"), KINDS), ("origins", args.get("origins"),
                                                                              ALL_ORIGINS)):
            if values is not None and (not isinstance(values, list) or any(v not in universe for v in values)):
                raise invalid(name, f"allowed: {', '.join(universe)}")
        limit = args.get("limit", 10)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            raise invalid("limit", "must be an integer 1-50")
        offset = 0
        if args.get("cursor"):
            try:
                offset = int(base64.urlsafe_b64decode(args["cursor"].encode()).decode())
            except Exception:
                raise invalid("cursor", "invalid cursor") from None
        where = [f"m.status IN ({','.join('?' * len(statuses))})"]
        params: list[Any] = list(statuses)
        for name, col in (("kinds", "kind"), ("origins", "origin")):
            if args.get(name):
                where.append(f"m.{col} IN ({','.join('?' * len(args[name]))})")
                params += args[name]
        if args.get("project_id"):
            where.append("m.project_id = ?")
            params.append(args["project_id"])
        if args.get("entity_id"):
            where.append("(m.subject_id = ? OR m.id IN (SELECT memory_id FROM memory_entities WHERE entity_id=?))")
            params += [args["entity_id"]] * 2
        if args.get("key_prefix"):
            kp = args["key_prefix"]
            if not isinstance(kp, str) or len(kp) > 120:
                raise invalid("key_prefix", "at most 120 characters")
            where.append("m.key LIKE ? ESCAPE '\\'")
            params.append(kp.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        order = ("CASE m.origin WHEN 'user_stated' THEN 0 ELSE 1 END, m.confidence DESC, m.updated_at DESC")
        if query and query.strip():
            if self.s.fts_available:
                fts_q = " OR ".join(f'"{t}"' for t in re.findall(r"\w+", query)) or '""'
                sql = (f"SELECT m.* FROM memories_fts f JOIN memories m ON m.seq = f.rowid WHERE memories_fts MATCH ? "
                       f"AND {' AND '.join(where)} ORDER BY bm25(memories_fts), {order} LIMIT ? OFFSET ?")
                params = [fts_q] + params
            else:
                like = [f"%{t}%" for t in re.findall(r"\w+", query)]
                where.append("(" + " OR ".join("m.content LIKE ?" for _ in like) + ")" if like else "1")
                params += like
                sql = f"SELECT m.* FROM memories m WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"
        else:
            sql = f"SELECT m.* FROM memories m WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"
        rows = self.s.q(sql, params + [limit + 1, offset])
        items = [self.contract(r, evidence_limit=3) for r in rows[:limit]]
        nxt = base64.urlsafe_b64encode(str(offset + limit).encode()).decode() if len(rows) > limit else None
        return {"items": items, "next_cursor": nxt}

    # ================================================================== validation
    def _validate_common(self, a: dict, warnings: list[str], *, for_create: bool) -> dict:
        out: dict[str, Any] = {}
        if "content" in a or for_create:
            c = a.get("content")
            if not isinstance(c, str) or not 1 <= len(c.strip()) or len(c) > 2000:
                raise invalid("content", "must be 1-2000 characters")
            out["content"] = c.strip()
            refuse_secrets("content", out["content"])
        if "kind" in a or for_create:
            if a.get("kind") not in KINDS:
                raise invalid("kind", f"must be one of {', '.join(KINDS)}")
            out["kind"] = a["kind"]
        if a.get("key") is not None:
            if not isinstance(a["key"], str) or len(a["key"]) > 120 or not KEY_RE.match(a["key"]):
                raise invalid("key", "lowercase dotted key, e.g. pref.answer_length")
            out["key"] = a["key"]
        elif "key" in a:
            out["key"] = None
        if "value" in a:
            try:
                encoded = dumps(a["value"])
            except (TypeError, ValueError):
                raise invalid("value", "must be JSON-serialisable") from None
            if len(encoded.encode()) > 2000:
                raise invalid("value", "at most 2000 bytes when serialised")
            refuse_secrets("value", encoded)
            out["value_json"] = encoded if a["value"] is not None else None
        if "sensitivity" in a:
            if a["sensitivity"] not in ("normal", "sensitive"):
                raise invalid("sensitivity", "normal or sensitive")
            out["sensitivity"] = a["sensitivity"]
        for f in ("valid_from", "valid_to"):
            if f in a:
                out[f] = _ts(a[f], f)
        if "subject_id" in a:
            out["subject_id"] = a["subject_id"]
        if "project_id" in a:
            pid = a["project_id"]
            if pid is not None:
                p = self.s.one("SELECT status FROM projects WHERE id=?", (pid,)) if is_id(pid, "prj") else None
                if p is None or p["status"] != "active":
                    raise invalid("project_id", "must reference an active project")
            out["project_id"] = pid
        if "entities" in a:
            ents = a["entities"]
            if not isinstance(ents, list) or len(ents) > 20:
                raise invalid("entities", "at most 20 items")
            out["entities"] = ents
        if "relationship" in a:
            out["relationship"] = a["relationship"]
        return out

    # ================================================================== create
    def create(self, a: dict, *, actor: str, agent_id: str | None, cli: bool = False) -> dict:
        allowed = {"content", "kind", "origin", "confidence", "key", "value", "subject_id", "project_id",
                   "entities", "valid_from", "valid_to", "supersedes_id", "sensitivity", "evidence", "relationship"}
        unknown = set(a) - allowed
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        origin = a.get("origin")
        if origin not in AGENT_ORIGINS:
            raise LalLiteError("PERMISSION_DENIED", "origin must be user_stated or agent_inferred") \
                if origin in ALL_ORIGINS else invalid("origin", "user_stated or agent_inferred")
        warnings: list[str] = []
        fields = self._validate_common(a, warnings, for_create=True)
        fields["confidence"] = _confidence(origin, a.get("confidence"), warnings)
        fields["origin"] = origin
        prepared = ev.prepare(self.s, self.perms, a.get("evidence"), origin)       # Phase A
        with self.s.write() as c:
            check_rate(self.s, actor, c)
            ev.recheck(self.s, c, prepared)                                         # Phase B
            sup = a.get("supersedes_id")
            if sup is not None:
                srow = c.execute("SELECT * FROM memories WHERE id=?", (sup,)).fetchone() if is_id(sup, "mem") else None
                if srow is None or srow["status"] != "active":
                    raise invalid("supersedes_id", "must reference an active memory")
            result = self._insert(c, fields, prepared, agent_id=agent_id, supersedes=sup, warnings=warnings)
            self.s.audit(actor, "memory.create", target_type="memory", target_id=result["memory_id"], counts=True,
                         action_taken=result["consolidation"]["action"])
        out = {"memory": self.get(result["memory_id"], agent=False), "consolidation": result["consolidation"],
               "evidence_results": result["evidence_results"], "entity_results": result["entity_results"],
               "relationship_id": result["relationship_id"]}
        return {"data": out, "warnings": warnings}

    def _resolve_subject(self, c, sid: str | None, warnings: list[str]) -> str:
        sid = sid or "ent_user"
        return self._resolve_entity_id(c, sid, "subject_id", warnings)

    def _resolve_entity_id(self, c, eid: Any, field: str, warnings: list[str]) -> str:
        if not (eid == "ent_user" or is_id(eid, "ent")):
            raise invalid(field, "invalid entity id")
        row = c.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()
        if row is None or row["status"] == "purged":
            raise invalid(field, "entity does not exist")
        if row["status"] == "merged":
            warnings.append(f"redirected_from_merged: {eid} -> {row['merged_into_id']}")
            row = c.execute("SELECT * FROM entities WHERE id=?", (row["merged_into_id"],)).fetchone()
        if row is None or row["status"] != "active":
            raise LalLiteError("INVALID_STATE", "entity is not active", status=row["status"] if row else "missing")
        return row["id"]

    def _resolve_entities(self, c, items: list, origin: str, confidence: float, warnings: list[str]):
        resolved, results, created = [], [], []
        now = self.s.clock.now()
        for i, item in enumerate(items or []):
            if not isinstance(item, dict):
                raise invalid(f"entities[{i}]", "must be an object")
            role = item.get("role", "mentions")
            if role not in ("about", "mentions") or set(item) - {"id", "new", "role"}:
                raise invalid(f"entities[{i}]", "fields: id or new, role (about|mentions)")
            if "id" in item:
                eid = self._resolve_entity_id(c, item["id"], f"entities[{i}].id", warnings)
                results.append({"index": i, "entity_id": eid, "action": "linked"})
            else:
                new = item.get("new")
                if not isinstance(new, dict) or set(new) - {"type", "name", "aliases"}:
                    raise invalid(f"entities[{i}].new", "fields: type, name, aliases")
                etype, name = new.get("type"), new.get("name")
                aliases = new.get("aliases", [])
                if etype not in AGENT_ENTITY_TYPES:
                    raise invalid(f"entities[{i}].new.type", f"one of {', '.join(AGENT_ENTITY_TYPES)}")
                if not isinstance(name, str) or not 1 <= len(name) <= 200:
                    raise invalid(f"entities[{i}].new.name", "1-200 characters")
                if not isinstance(aliases, list) or len(aliases) > 10 or any(
                        not isinstance(x, str) or not 1 <= len(x) <= 200 for x in aliases):
                    raise invalid(f"entities[{i}].new.aliases", "up to 10 strings of 1-200 characters")
                target = normalize(name)
                matches = []
                for r in c.execute("SELECT * FROM entities WHERE type=? AND status='active'", (etype,)).fetchall():
                    names = [r["name"] or ""] + json.loads(r["aliases_json"])
                    if any(normalize(n) == target for n in names):
                        matches.append(r)
                if len(matches) > 1:
                    raise LalLiteError("INVALID_INPUT", "several entities match; pass one id", field=f"entities[{i}]",
                                       reason="ambiguous", candidates=[{"id": m["id"], "name": m["name"],
                                                                       "aliases": json.loads(m["aliases_json"])}
                                                                      for m in matches])
                if matches:
                    eid = matches[0]["id"]
                    known = {normalize(x) for x in [matches[0]["name"]] + json.loads(matches[0]["aliases_json"])}
                    missing = [a for a in aliases if normalize(a) not in known]
                    if missing:
                        warnings.append(f"aliases not added to {eid} (user can add via CLI): {missing}")
                    results.append({"index": i, "entity_id": eid, "action": "matched"})
                else:
                    eid = new_id("ent")
                    c.execute("INSERT INTO entities(id,type,name,aliases_json,origin,confidence,status,created_at,"
                              "updated_at) VALUES (?,?,?,?,?,?,'active',?,?)",
                              (eid, etype, name, json.dumps(aliases), origin, confidence, now, now))
                    created.append(eid)
                    results.append({"index": i, "entity_id": eid, "action": "created"})
            resolved.append((eid, role))
        return resolved, results, created

    def _endpoint(self, c, value: Any, resolved: list, field: str, warnings: list[str]) -> str:
        if value == "user":
            return "ent_user"
        if isinstance(value, dict) and set(value) == {"entity_index"}:
            idx = value["entity_index"]
            if not isinstance(idx, int) or not 0 <= idx < len(resolved):
                raise invalid(field, "entity_index out of range")
            return resolved[idx][0]
        return self._resolve_entity_id(c, value, field, warnings)

    def _create_relationship(self, c, rel: Any, memory_id: str, resolved: list, origin: str, confidence: float,
                             agent_id, warnings: list[str], supersedes: str | None = None) -> str:
        if not isinstance(rel, dict) or set(rel) - {"type", "source", "target", "attributes"} or \
                not {"type", "source", "target"} <= set(rel):
            raise invalid("relationship", "fields: type, source, target, attributes")
        if rel["type"] not in REL_TYPES:
            raise invalid("relationship.type", f"one of {', '.join(REL_TYPES)}")
        attrs = rel.get("attributes", {})
        if not isinstance(attrs, dict) or len(attrs) > 10:
            raise invalid("relationship.attributes", "object with at most 10 properties")
        src = self._endpoint(c, rel["source"], resolved, "relationship.source", warnings)
        tgt = self._endpoint(c, rel["target"], resolved, "relationship.target", warnings)
        if src == tgt:
            raise invalid("relationship", "source and target must differ")
        rid = new_id("rel")
        now = self.s.clock.now()
        c.execute("INSERT INTO relationships(id,source_id,target_id,type,attributes_json,origin,confidence,status,"
                  "asserted_by_memory_id,supersedes_id,agent_id,created_at,updated_at) "
                  "VALUES (?,?,?,?,?,?,?,'active',?,?,?,?,?)",
                  (rid, src, tgt, rel["type"], dumps(attrs), origin, confidence, memory_id, supersedes, agent_id,
                   now, now))
        return rid

    def _fts_add(self, c, seq: int, content: str, key: str | None) -> None:
        if self.s.fts_available:
            c.execute("INSERT INTO memories_fts(rowid, content, key) VALUES (?,?,?)", (seq, content, key or ""))

    def _fts_remove(self, c, row) -> None:
        if self.s.fts_available and row["content"] is not None:
            c.execute("INSERT INTO memories_fts(memories_fts, rowid, content, key) VALUES ('delete',?,?,?)",
                      (row["seq"], row["content"], row["key"] or ""))

    def _set_relationship_status(self, c, memory_id: str, status: str, *, restore: bool = False) -> None:
        now = self.s.clock.now()
        if restore:
            c.execute("UPDATE relationships SET status=status_before_delete, status_before_delete=NULL, updated_at=?,"
                      " version=version+1 WHERE asserted_by_memory_id=? AND status='deleted'", (now, memory_id))
        elif status == "deleted":
            c.execute("UPDATE relationships SET status_before_delete=status, status='deleted', updated_at=?, "
                      "version=version+1 WHERE asserted_by_memory_id=? AND status NOT IN ('deleted','purged')",
                      (now, memory_id))
        else:
            c.execute("UPDATE relationships SET status=?, updated_at=?, version=version+1 "
                      "WHERE asserted_by_memory_id=? AND status NOT IN ('deleted','purged')",
                      (status, now, memory_id))

    def _supersede(self, c, old, new_id_: str, valid_from: str | None) -> None:
        now = self.s.clock.now()
        c.execute("UPDATE memories SET status='superseded', superseded_by_id=?, valid_to=COALESCE(valid_to, ?), "
                  "updated_at=?, version=version+1 WHERE id=?", (new_id_, valid_from or now, now, old["id"]))
        c.execute("UPDATE memories SET supersedes_id=COALESCE(supersedes_id, ?) WHERE id=?", (old["id"], new_id_))
        self._set_relationship_status(c, old["id"], "superseded")
        for cf in c.execute("SELECT * FROM memory_conflicts WHERE status='open' AND (memory_a_id=? OR memory_b_id=?)",
                            (old["id"], old["id"])).fetchall():
            winner = "resolved_b" if cf["memory_a_id"] == old["id"] else "resolved_a"
            c.execute("UPDATE memory_conflicts SET status=?, resolved_at=?, resolved_by='system', "
                      "resolution_note='superseded' WHERE id=?", (winner, now, cf["id"]))

    def _open_conflict(self, c, kind: str, a: str, b: str, rule: str) -> str:
        cid = new_id("cfl")
        c.execute("INSERT INTO memory_conflicts(id,kind,memory_a_id,memory_b_id,rule,status,detected_at) "
                  "VALUES (?,?,?,?,?,'open',?)", (cid, kind, a, b, rule, self.s.clock.now()))
        return cid

    def _insert(self, c, f: dict, prepared, *, agent_id, supersedes: str | None, warnings: list[str],
                inherit_evidence_from: str | None = None, relationship_override: Any = "__absent__",
                skip_consolidation_ids: tuple = ()) -> dict:
        now = self.s.clock.now()
        subject = self._resolve_subject(c, f.get("subject_id"), warnings)
        chash = content_hash(f["content"])
        consolidation: dict[str, Any] = {"action": "created", "duplicate_of": None, "conflicts": []}
        # R2: exact duplicate of an active memory with the same subject
        if supersedes is None and inherit_evidence_from is None:
            dup = c.execute("SELECT id FROM memories WHERE subject_id=? AND content_hash=? AND status='active'",
                            (subject, chash)).fetchone()
            if dup:
                ids = ev.insert(self.s, c, prepared, agent_id)
                ev.link(self.s, c, ids, "memory", dup["id"])
                return {"memory_id": dup["id"], "consolidation": {"action": "deduplicated", "duplicate_of": dup["id"],
                                                                   "conflicts": []},
                        "evidence_results": [{"index": i, "evidence_id": e, "verification":
                                              prepared[i].verification} for i, e in enumerate(ids)],
                        "entity_results": [], "relationship_id": None}
        resolved, ent_results, created_entities = self._resolve_entities(
            c, f.get("entities"), f["origin"], f["confidence"], warnings)
        mid = new_id("mem")
        c.execute(
            "INSERT INTO memories(id,kind,subject_id,project_id,content,key,value_json,content_hash,origin,"
            "confidence,sensitivity,status,supersedes_id,valid_from,valid_to,agent_id,created_at,updated_at,"
            "metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,'active',?,?,?,?,?,?,?)",
            (mid, f["kind"], subject, f.get("project_id"), f["content"], f.get("key"), f.get("value_json"), chash,
             f["origin"], f["confidence"], f.get("sensitivity", "normal"), supersedes, f.get("valid_from"),
             f.get("valid_to"), agent_id, now, now, dumps(f.get("metadata", {}))))
        seq = c.execute("SELECT seq FROM memories WHERE id=?", (mid,)).fetchone()[0]
        self._fts_add(c, seq, f["content"], f.get("key"))
        for eid, role in resolved:
            existing = c.execute("SELECT role FROM memory_entities WHERE memory_id=? AND entity_id=?",
                                 (mid, eid)).fetchone()
            if existing is None:
                c.execute("INSERT INTO memory_entities VALUES (?,?,?)", (mid, eid, role))
            elif role == "about":
                c.execute("UPDATE memory_entities SET role='about' WHERE memory_id=? AND entity_id=?", (mid, eid))
        ev_ids = ev.insert(self.s, c, prepared, agent_id)
        if inherit_evidence_from:
            ev_ids = ev.linked_ids(c, "memory", inherit_evidence_from) + ev_ids
        ev.link(self.s, c, ev_ids, "memory", mid)
        for eid in created_entities:
            ev.link(self.s, c, ev_ids, "entity", eid)
        rel_id = None
        rel_input = f.get("relationship") if relationship_override == "__absent__" else relationship_override
        if rel_input not in (None, "__copy__"):
            rel_id = self._create_relationship(c, rel_input, mid, resolved, f["origin"], f["confidence"], agent_id,
                                               warnings)
        elif rel_input == "__copy__" and supersedes:
            old_rel = c.execute("SELECT * FROM relationships WHERE asserted_by_memory_id=? AND status<>'purged'",
                                (supersedes,)).fetchone()
            if old_rel:
                rel_id = new_id("rel")
                c.execute("INSERT INTO relationships(id,source_id,target_id,type,attributes_json,origin,confidence,"
                          "status,asserted_by_memory_id,supersedes_id,agent_id,created_at,updated_at) "
                          "VALUES (?,?,?,?,?,?,?,'active',?,?,?,?,?)",
                          (rel_id, old_rel["source_id"], old_rel["target_id"], old_rel["type"],
                           old_rel["attributes_json"], f["origin"], f["confidence"], mid, old_rel["id"], agent_id,
                           now, now))
        if rel_id:
            ev.link(self.s, c, ev_ids, "relationship", rel_id)
        # R1: explicit supersede
        if supersedes:
            old = c.execute("SELECT * FROM memories WHERE id=?", (supersedes,)).fetchone()
            self._supersede(c, old, mid, f.get("valid_from"))
            consolidation["action"] = "superseded_previous"
        else:
            self._consolidate(c, mid, subject, f, consolidation, skip_consolidation_ids)
        return {"memory_id": mid, "consolidation": consolidation,
                "evidence_results": [{"index": i, "evidence_id": e, "verification": prepared[i].verification}
                                     for i, e in enumerate(ev_ids[-len(prepared):] if prepared else [])],
                "entity_results": ent_results, "relationship_id": rel_id}

    def _consolidate(self, c, mid: str, subject: str, f: dict, consolidation: dict, skip: tuple = ()) -> None:
        """R3–R6 against active memories with the same subject (§11.3)."""
        origin = f["origin"]
        if f.get("key"):
            others = c.execute("SELECT * FROM memories WHERE subject_id=? AND key=? AND status='active' AND id<>?",
                               (subject, f["key"], mid)).fetchall()
            for o in others:
                if o["id"] in skip:
                    continue
                same = (o["value_json"] == f.get("value_json") if (o["value_json"] or f.get("value_json"))
                        else o["content_hash"] == content_hash(f["content"]))
                if same:
                    continue
                if origin == "user_stated" and o["origin"] != "user_stated":
                    self._supersede(c, o, mid, f.get("valid_from"))                       # R3 (and older imports)
                    consolidation["action"] = "superseded_previous"
                elif origin == "user_stated":
                    self._supersede(c, o, mid, f.get("valid_from"))                       # R4
                    consolidation["action"] = "superseded_previous"
                else:
                    consolidation["conflicts"].append(self._open_conflict(c, "contradiction", o["id"], mid, "R5"))
            return
        if self.s.fts_available:
            # candidates via the full-text index (top 20 by bm25), so this stays fast at scale
            terms = list(dict.fromkeys(re.findall(r"\w+", f["content"])))[:30]
            if not terms:
                return
            candidates = c.execute(
                "SELECT m.id, m.content FROM memories_fts JOIN memories m ON m.seq = memories_fts.rowid "
                "WHERE memories_fts MATCH ? AND m.subject_id=? AND m.kind=? AND m.status='active' AND m.id<>? "
                "ORDER BY bm25(memories_fts) LIMIT 20",
                (" OR ".join(f'"{w}"' for w in terms), subject, f["kind"], mid)).fetchall()
        else:
            candidates = c.execute("SELECT id, content FROM memories WHERE subject_id=? AND kind=? AND "
                                   "status='active' AND id<>?", (subject, f["kind"], mid)).fetchall()
        for o in candidates:
            if o["id"] not in skip and jaccard(o["content"], f["content"]) >= NEAR_DUP:
                consolidation["conflicts"].append(self._open_conflict(c, "duplicate_candidate", o["id"], mid, "R6"))

    # ================================================================== update (§8.3.1)
    def update(self, a: dict, *, actor: str, agent_id: str | None) -> dict:
        op = a.get("operation")
        if op not in ("edit", "retract"):
            raise invalid("operation", "edit or retract")
        allowed = {"operation", "id", "expected_version", "changes", "origin", "reason", "evidence"} if op == "edit" \
            else {"operation", "id", "expected_version", "reason", "evidence"}
        unknown = set(a) - allowed
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field for this operation")
        ver = a.get("expected_version")
        if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
            raise invalid("expected_version", "positive integer required")
        reason = a.get("reason")
        if not isinstance(reason, str) or not 1 <= len(reason) <= 300:
            raise invalid("reason", "1-300 characters required")
        row = self._row(a.get("id"))
        warnings: list[str] = []
        if op == "retract":
            prepared = ev.prepare(self.s, self.perms, a.get("evidence"), "agent_inferred") if a.get("evidence") else []
            with self.s.write() as c:
                check_rate(self.s, actor, c)
                ev.recheck(self.s, c, prepared)
                cur = self._current(c, row["id"], ver, need_status="active")
                now = self.s.clock.now()
                c.execute("UPDATE memories SET status='retracted', retracted_at=?, retracted_by=?, retracted_reason=?, "
                          "updated_at=?, version=version+1 WHERE id=?", (now, actor, reason, now, cur["id"]))
                self._set_relationship_status(c, cur["id"], "retracted")
                resolved = []
                for cf in c.execute("SELECT * FROM memory_conflicts WHERE status='open' AND "
                                    "(memory_a_id=? OR memory_b_id=?)", (cur["id"], cur["id"])).fetchall():
                    winner = "resolved_b" if cf["memory_a_id"] == cur["id"] else "resolved_a"
                    c.execute("UPDATE memory_conflicts SET status=?, resolved_at=?, resolved_by=?, "
                              "resolution_note='retracted' WHERE id=?", (winner, now, actor, cf["id"]))
                    resolved.append(cf["id"])
                if prepared:
                    ev.link(self.s, c, ev.insert(self.s, c, prepared, agent_id), "memory", cur["id"])
                self.s.audit(actor, "memory.retract", target_type="memory", target_id=cur["id"], counts=True)
            return {"data": {"memory": self.get(row["id"], agent=False), "resolved_conflicts": resolved},
                    "warnings": warnings}
        changes = a.get("changes")
        if not isinstance(changes, dict) or not changes:
            raise invalid("changes", "at least one field required")
        unknown = set(changes) - set(CONTENT_FIELDS) - set(META_FIELDS)
        if unknown:
            raise invalid(f"changes.{sorted(unknown)[0]}", "unknown field")
        content_bearing = bool(set(changes) & set(CONTENT_FIELDS))
        origin = a.get("origin")
        if content_bearing and origin not in AGENT_ORIGINS:
            raise invalid("origin", "required for content changes: user_stated or agent_inferred")
        if not content_bearing and origin is not None:
            raise invalid("origin", "not allowed for metadata-only edits")
        fields = self._validate_common(changes, warnings, for_create=False)
        eff_origin = origin or row["origin"]
        if "confidence" in changes or content_bearing:
            conf_src = changes.get("confidence", row["confidence"] if eff_origin == row["origin"] else None)
            fields["confidence"] = _confidence(eff_origin if eff_origin in AGENT_ORIGINS else "user_stated",
                                               conf_src, warnings)
        prepared = ev.prepare(self.s, self.perms, a.get("evidence"), eff_origin) if (a.get("evidence") or (
            content_bearing and eff_origin == "user_stated")) else []
        with self.s.write() as c:
            check_rate(self.s, actor, c)
            ev.recheck(self.s, c, prepared)
            cur = self._current(c, row["id"], ver, need_status="active")
            now = self.s.clock.now()
            if not content_bearing:
                sets, params = [], []
                for col in ("confidence", "valid_from", "valid_to", "sensitivity"):
                    if col in fields:
                        sets.append(f"{col}=?")
                        params.append(fields[col])
                if "entities" in fields:
                    resolved, _, created = self._resolve_entities(c, fields["entities"], cur["origin"],
                                                                  cur["confidence"], warnings)
                    c.execute("DELETE FROM memory_entities WHERE memory_id=?", (cur["id"],))
                    for eid, role in resolved:
                        c.execute("INSERT OR REPLACE INTO memory_entities VALUES (?,?,?)", (cur["id"], eid, role))
                    for eid in created:
                        ev.link(self.s, c, ev.linked_ids(c, "memory", cur["id"]), "entity", eid)
                c.execute(f"UPDATE memories SET {', '.join(sets + ['updated_at=?', 'version=version+1'])} WHERE id=?",
                          params + [now, cur["id"]])
                if prepared:
                    ev.link(self.s, c, ev.insert(self.s, c, prepared, agent_id), "memory", cur["id"])
                self.s.audit(actor, "memory.edit", target_type="memory", target_id=cur["id"], counts=True,
                             mode="in_place")
                new_mid, mode = cur["id"], "in_place"
            else:
                merged = {"content": cur["content"], "kind": cur["kind"], "key": cur["key"],
                          "value_json": cur["value_json"], "subject_id": cur["subject_id"],
                          "project_id": cur["project_id"], "sensitivity": cur["sensitivity"],
                          "valid_from": cur["valid_from"], "valid_to": None,
                          "entities": [{"id": r["entity_id"], "role": r["role"]} for r in
                                       c.execute("SELECT entity_id, role FROM memory_entities WHERE memory_id=?",
                                                 (cur["id"],)).fetchall()]}
                merged.update({k: v for k, v in fields.items() if k != "relationship"})
                merged["origin"] = origin
                merged.setdefault("confidence", 1.0)
                rel_override = fields["relationship"] if "relationship" in changes else "__copy__"
                result = self._insert(c, merged, prepared, agent_id=agent_id, supersedes=cur["id"],
                                      warnings=warnings, inherit_evidence_from=cur["id"],
                                      relationship_override=rel_override)
                new_mid, mode = result["memory_id"], "superseded"
                self._consolidate(c, new_mid, c.execute("SELECT subject_id FROM memories WHERE id=?",
                                                        (new_mid,)).fetchone()[0], merged,
                                  {"action": "", "conflicts": []}, skip=(cur["id"],))
                self.s.audit(actor, "memory.edit", target_type="memory", target_id=new_mid, counts=True,
                             mode="superseded", previous=cur["id"])
        return {"data": {"previous": self.get(row["id"], agent=False), "current": self.get(new_mid, agent=False),
                         "mode": mode}, "warnings": warnings}

    def _current(self, c, mid: str, ver: int, need_status: str | None = None):
        cur = c.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
        if cur["version"] != ver:
            raise LalLiteError("VERSION_CONFLICT", "memory changed; re-read it", current_version=cur["version"])
        if need_status and cur["status"] != need_status:
            raise LalLiteError("INVALID_STATE", f"memory is {cur['status']}", status=cur["status"])
        return cur

    # ================================================================== delete / restore / reinstate
    def delete(self, a: dict, *, actor: str) -> dict:
        unknown = set(a) - {"id", "expected_version", "reason"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        reason = a.get("reason")
        if reason is not None and (not isinstance(reason, str) or len(reason) > 300):
            raise invalid("reason", "at most 300 characters")
        row = self._row(a.get("id"))
        with self.s.write() as c:
            check_rate(self.s, actor, c)
            cur = c.execute("SELECT * FROM memories WHERE id=?", (row["id"],)).fetchone()
            if "expected_version" in a and a["expected_version"] != cur["version"]:
                raise LalLiteError("VERSION_CONFLICT", "memory changed; re-read it", current_version=cur["version"])
            self._soft_delete(c, cur, actor, reason)
            self.s.audit(actor, "memory.delete", target_type="memory", target_id=cur["id"], counts=True)
        return {"data": {"id": row["id"], "status": "deleted", "restorable": True,
                         "restore_hint": f"lallite memory restore {row['id']}"}, "warnings": []}

    def _soft_delete(self, c, cur, actor: str, reason: str | None) -> None:
        if cur["status"] not in SEARCHABLE_STATUSES:
            raise LalLiteError("INVALID_STATE", f"memory is {cur['status']}", status=cur["status"])
        now = self.s.clock.now()
        self._fts_remove(c, cur)
        c.execute("UPDATE memories SET status_before_delete=status, status='deleted', deleted_at=?, deleted_by=?, "
                  "deleted_reason=?, updated_at=?, version=version+1 WHERE id=?", (now, actor, reason, now, cur["id"]))
        self._set_relationship_status(c, cur["id"], "deleted")

    def restore(self, mid: str, actor: str = "cli") -> dict:
        row = self._row(mid)
        with self.s.write() as c:
            if row["status"] != "deleted":
                raise LalLiteError("INVALID_STATE", f"memory is {row['status']}", status=row["status"])
            self._restore_row(c, row)
            self.s.audit(actor, "memory.restore", target_type="memory", target_id=mid)
        return self.get(mid, agent=False)

    def _restore_row(self, c, row) -> list[str]:
        now = self.s.clock.now()
        c.execute("UPDATE memories SET status=status_before_delete, status_before_delete=NULL, deleted_at=NULL, "
                  "deleted_by=NULL, deleted_reason=NULL, updated_at=?, version=version+1 WHERE id=?", (now, row["id"]))
        self._fts_add(c, row["seq"], row["content"], row["key"])
        self._set_relationship_status(c, row["id"], "", restore=True)
        new = c.execute("SELECT * FROM memories WHERE id=?", (row["id"],)).fetchone()
        report: dict[str, Any] = {"conflicts": []}
        if new["status"] == "active":
            f = {"origin": "agent_inferred", "key": new["key"], "value_json": new["value_json"],
                 "content": new["content"], "kind": new["kind"]}
            self._consolidate(c, new["id"], new["subject_id"], f, report)      # report conflicts only
        return report["conflicts"]

    def reinstate(self, mid: str, actor: str = "cli") -> dict:
        row = self._row(mid)
        with self.s.write() as c:
            if row["status"] != "retracted":
                raise LalLiteError("INVALID_STATE", f"memory is {row['status']}", status=row["status"])
            c.execute("UPDATE memories SET status='active', retracted_at=NULL, retracted_by=NULL, "
                      "retracted_reason=NULL, updated_at=?, version=version+1 WHERE id=?", (self.s.clock.now(), mid))
            self._set_relationship_status(c, mid, "active")
            self.s.audit(actor, "memory.reinstate", target_type="memory", target_id=mid)
        return self.get(mid, agent=False)

    # ================================================================== purge (§12.3, §12.5)
    def purge_in_tx(self, c, mid: str, with_shared: bool = False) -> dict:
        row = c.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
        if row is None or row["status"] == "purged":
            raise LalLiteError("NOT_FOUND", "memory not found")
        if row["status"] != "deleted":
            raise LalLiteError("INVALID_STATE", "only deleted memories can be purged", status=row["status"])
        now = self.s.clock.now()
        report = ev.unlink_for_purge(self.s, c, "memory", mid, with_shared)
        for rel in c.execute("SELECT id FROM relationships WHERE asserted_by_memory_id=? AND status<>'purged'",
                             (mid,)).fetchall():
            ev.unlink_for_purge(self.s, c, "relationship", rel["id"], with_shared)
            c.execute("UPDATE relationships SET status='purged', attributes_json='{}', purged_at=?, updated_at=? "
                      "WHERE id=?", (now, now, rel["id"]))
        c.execute("DELETE FROM memory_entities WHERE memory_id=?", (mid,))
        c.execute("DELETE FROM memory_conflicts WHERE memory_a_id=? OR memory_b_id=?", (mid, mid))
        c.execute("UPDATE memories SET content=NULL, key=NULL, value_json=NULL, content_hash=NULL, metadata_json='{}', "
                  "retracted_reason=NULL, deleted_reason=NULL, status='purged', purged_at=?, updated_at=? WHERE id=?",
                  (now, now, mid))
        return report

    def purge(self, ids: list[str], with_shared: bool = False, actor: str = "cli") -> dict:
        totals: dict[str, int] = {}
        with self.s.write() as c:
            for mid in ids:
                for k, v in self.purge_in_tx(c, mid, with_shared).items():
                    totals[k] = totals.get(k, 0) + v
            self.s.audit(actor, "purge.memory", count=len(ids), ids=ids)
        self.s.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"purged": len(ids), **totals}

    def shared_evidence_preview(self, ids: list[str]) -> int:
        n = 0
        for mid in ids:
            for eid in ev.linked_ids(self.s.conn, "memory", mid):
                others = self.s.one("SELECT count(*) FROM evidence_links WHERE evidence_id=? AND NOT "
                                    "(target_type='memory' AND target_id IN (%s))" % ",".join("?" * len(ids)),
                                    (eid, *ids))[0]
                n += others > 0
        return n

    # ================================================================== conflicts (CLI)
    def conflicts(self, status: str = "open") -> list[dict]:
        return [dict(r) for r in self.s.q("SELECT * FROM memory_conflicts WHERE status=? ORDER BY detected_at",
                                          (status,))]

    def resolve_conflict(self, cid: str, resolution: str, note: str | None = None) -> None:
        if resolution not in ("resolved_a", "resolved_b", "resolved_both_valid", "dismissed"):
            raise invalid("resolution", "resolved_a, resolved_b, resolved_both_valid or dismissed")
        with self.s.write() as c:
            row = c.execute("SELECT * FROM memory_conflicts WHERE id=?", (cid,)).fetchone()
            if row is None or row["status"] != "open":
                raise LalLiteError("NOT_FOUND", "no open conflict with that id")
            c.execute("UPDATE memory_conflicts SET status=?, resolved_at=?, resolved_by='cli', resolution_note=? "
                      "WHERE id=?", (resolution, self.s.clock.now(), note, cid))
            self.s.audit("cli", "conflict.resolve", target_type="conflict", target_id=cid, resolution=resolution)

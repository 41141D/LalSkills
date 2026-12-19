"""Deterministic User-Oriented Model projection (architecture §7.5). No LLM; computed on request."""

from __future__ import annotations

from .errors import invalid
from .store import Store

SECTIONS = ("identity", "preferences", "goals", "constraints", "people", "projects")
KIND_SECTION = {"preference": "preferences", "goal": "goals", "constraint": "constraints"}
ORDER = ("CASE origin WHEN 'user_stated' THEN 0 ELSE 1 END, confidence DESC, updated_at DESC")


def _summary(row) -> dict:
    return {"id": row["id"], "content": row["content"], "origin": row["origin"], "confidence": row["confidence"],
            "updated_at": row["updated_at"]}


def profile(store: Store, args: dict) -> dict:
    unknown = set(args) - {"sections", "max_items_per_section"}
    if unknown:
        raise invalid(sorted(unknown)[0], "unknown field")
    sections = args.get("sections") or list(SECTIONS)
    if not isinstance(sections, list) or any(s not in SECTIONS for s in sections):
        raise invalid("sections", f"subset of {', '.join(SECTIONS)}")
    n = args.get("max_items_per_section", 20)
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 50:
        raise invalid("max_items_per_section", "integer 1-50")
    explicit = bool(args.get("sections"))
    sens = "" if explicit else " AND sensitivity='normal'"
    out: dict = {"generated_at": store.clock.now(), "schema_version": 1}
    base = f"SELECT * FROM memories WHERE status='active' AND subject_id='ent_user'{sens}"
    if "identity" in sections:
        out["identity"] = [_summary(r) for r in store.q(
            f"{base} AND kind='fact' AND (key LIKE 'identity.%' OR key IS NULL) AND project_id IS NULL "
            f"ORDER BY {ORDER} LIMIT ?", (n,))]
    for kind, section in KIND_SECTION.items():
        if section in sections:
            out[section] = [_summary(r) for r in store.q(f"{base} AND kind=? ORDER BY {ORDER} LIMIT ?", (kind, n))]
    if "people" in sections:
        people = []
        for e in store.q("SELECT * FROM entities WHERE type='person' AND status='active' ORDER BY updated_at DESC "
                         "LIMIT ?", (n,)):
            rels = store.q("SELECT type FROM relationships WHERE status='active' AND ((source_id='ent_user' AND "
                           "target_id=?) OR (target_id='ent_user' AND source_id=?))", (e["id"], e["id"]))
            people.append({"id": e["id"], "name": e["name"], "relationships_to_user": [r["type"] for r in rels]})
        out["people"] = people
    if "projects" in sections:
        out["projects"] = [{"id": p["id"], "name": p["name"], "last_activity": p["last_scanned_at"] or p["updated_at"]}
                           for p in store.q("SELECT * FROM projects WHERE status='active' ORDER BY updated_at DESC "
                                            "LIMIT ?", (n,))]
    out["open_conflicts"] = store.one("SELECT count(*) FROM memory_conflicts WHERE status='open'")[0]
    out["counts"] = {"active_memories": store.one("SELECT count(*) FROM memories WHERE status='active'")[0],
                     "inferred": store.one("SELECT count(*) FROM memories WHERE status='active' AND "
                                           "origin='agent_inferred'")[0]}
    return out

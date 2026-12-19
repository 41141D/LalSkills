"""Normative input schemas for the 16 tools (architecture Appendix B), as JSON Schema 2020-12."""

from __future__ import annotations

from typing import Any


def _id(prefix: str) -> dict:
    if prefix == "ent":
        return {"type": "string", "pattern": "^(ent_user|ent_[0-9a-f]{32})$"}
    return {"type": "string", "pattern": f"^{prefix}_[0-9a-f]{{32}}$"}


def obj(props: dict, required: list[str] | None = None, **extra: Any) -> dict:
    out = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        out["required"] = required
    out.update(extra)
    return out


TIME = {"type": "string", "format": "date-time", "maxLength": 40}
LIMIT = {"type": "integer", "minimum": 1, "maximum": 50, "default": 10}
CURSOR = {"type": "string", "maxLength": 200}
KIND = {"enum": ["fact", "preference", "goal", "constraint", "event", "note"]}
AGENT_ORIGIN = {"enum": ["user_stated", "agent_inferred"]}
ROLE = {"enum": ["about", "mentions"], "default": "mentions"}
KEY = {"type": "string", "maxLength": 120, "pattern": r"^[a-z0-9]+(\.[a-z0-9_-]+)*$"}
EXCERPT = {"type": "string", "minLength": 1, "maxLength": 500}
REL_PATH = {"type": "string", "minLength": 1, "maxLength": 1024}
CONFIDENCE = {"type": "number", "minimum": 0, "maximum": 1}
SENSITIVITY = {"enum": ["normal", "sensitive"]}

ENTITY_REF = {"oneOf": [
    obj({"id": _id("ent"), "role": ROLE}, ["id"]),
    obj({"role": ROLE, "new": obj({
        "type": {"enum": ["person", "organization", "place", "technology", "topic", "document"]},
        "name": {"type": "string", "minLength": 1, "maxLength": 200},
        "aliases": {"type": "array", "maxItems": 10, "items": {"type": "string", "minLength": 1, "maxLength": 200}},
    }, ["type", "name"])}, ["new"]),
]}
ENDPOINT = {"oneOf": [{"const": "user"},
                      obj({"entity_index": {"type": "integer", "minimum": 0, "maximum": 19}}, ["entity_index"]),
                      _id("ent")]}
RELATIONSHIP = obj({
    "type": {"enum": ["works_on", "member_of", "knows", "uses", "located_in", "part_of", "depends_on", "owns",
                      "related_to"]},
    "source": ENDPOINT, "target": ENDPOINT, "attributes": {"type": "object", "maxProperties": 10},
}, ["type", "source", "target"])
EVIDENCE = {"type": "array", "minItems": 1, "maxItems": 5, "items": {"oneOf": [
    obj({"source_type": {"const": "conversation"}, "excerpt": EXCERPT}, ["source_type"]),
    obj({"source_type": {"const": "file"}, "project_id": _id("prj"), "rel_path": REL_PATH, "excerpt": EXCERPT,
         "content_hash": {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"}},
        ["source_type", "project_id", "rel_path"]),
    obj({"source_type": {"const": "web"}, "url": {"type": "string", "maxLength": 2048, "pattern": "^https?://"},
         "excerpt": EXCERPT, "retrieved_at": TIME}, ["source_type", "url"]),
    obj({"source_type": {"const": "existing"}, "evidence_id": _id("evd")}, ["source_type", "evidence_id"]),
]}}

SCHEMAS: dict[str, dict] = {
    "get_user_profile": obj({
        "sections": {"type": "array", "uniqueItems": True, "items": {
            "enum": ["identity", "preferences", "goals", "constraints", "people", "projects"]}},
        "max_items_per_section": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20}}),
    "search_memories": obj({
        "query": {"type": "string", "maxLength": 500}, "kinds": {"type": "array", "items": KIND},
        "origins": {"type": "array", "items": {"enum": ["user_stated", "agent_inferred", "observed", "imported",
                                                        "legacy_import"]}},
        "statuses": {"type": "array", "items": {"enum": ["active", "superseded", "retracted"]}},
        "project_id": _id("prj"), "entity_id": _id("ent"), "key_prefix": {"type": "string", "maxLength": 120},
        "limit": LIMIT, "cursor": CURSOR}),
    "create_memory": obj({
        "content": {"type": "string", "minLength": 1, "maxLength": 2000}, "kind": KIND, "origin": AGENT_ORIGIN,
        "confidence": CONFIDENCE, "key": KEY, "value": {}, "subject_id": _id("ent"), "project_id": _id("prj"),
        "entities": {"type": "array", "maxItems": 20, "items": ENTITY_REF}, "valid_from": TIME, "valid_to": TIME,
        "supersedes_id": _id("mem"), "sensitivity": SENSITIVITY, "evidence": EVIDENCE,
        "relationship": RELATIONSHIP},
        ["content", "kind", "origin"],
        **{"if": {"properties": {"origin": {"const": "agent_inferred"}}}, "then": {"required": ["confidence"]}}),
    "update_memory": {"type": "object", "oneOf": [
        obj({"operation": {"const": "edit"}, "id": _id("mem"),
             "expected_version": {"type": "integer", "minimum": 1},
             "changes": obj({
                 "content": {"type": "string", "minLength": 1, "maxLength": 2000}, "key": KEY, "value": {},
                 "kind": KIND, "subject_id": _id("ent"), "project_id": {"oneOf": [_id("prj"), {"type": "null"}]},
                 "confidence": CONFIDENCE, "valid_from": TIME, "valid_to": TIME, "sensitivity": SENSITIVITY,
                 "entities": {"type": "array", "maxItems": 20, "items": ENTITY_REF},
                 "relationship": {"oneOf": [RELATIONSHIP, {"type": "null"}]}}, minProperties=1),
             "origin": AGENT_ORIGIN, "reason": {"type": "string", "minLength": 1, "maxLength": 300},
             "evidence": EVIDENCE}, ["operation", "id", "expected_version", "changes", "reason"]),
        obj({"operation": {"const": "retract"}, "id": _id("mem"),
             "expected_version": {"type": "integer", "minimum": 1},
             "reason": {"type": "string", "minLength": 1, "maxLength": 300}, "evidence": EVIDENCE},
            ["operation", "id", "expected_version", "reason"]),
    ]},
    "delete_memory": obj({"id": _id("mem"), "expected_version": {"type": "integer", "minimum": 1},
                          "reason": {"type": "string", "maxLength": 300}}, ["id"]),
    "list_projects": obj({"status": {"enum": ["active", "archived"]}, "limit": LIMIT, "cursor": CURSOR}),
    "get_project_context": obj({"project_id": _id("prj"),
                                "detail": {"enum": ["summary", "standard", "full"], "default": "summary"},
                                "max_files": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}},
                               ["project_id"]),
    "get_project_history": obj({"project_id": _id("prj"), "since": TIME, "until": TIME,
                                "kinds": {"type": "array", "uniqueItems": True,
                                          "items": {"enum": ["commit", "file_change", "memory"]}},
                                "limit": LIMIT, "cursor": CURSOR}, ["project_id"]),
    "search_project_files": obj({"query": {"type": "string", "minLength": 1, "maxLength": 200},
                                 "project_id": _id("prj"), "path_glob": {"type": "string", "maxLength": 256},
                                 "mode": {"enum": ["path", "content"], "default": "path"}, "limit": LIMIT},
                                ["query"]),
    "get_recent_project_changes": obj({"project_id": _id("prj"), "since": TIME, "limit": LIMIT}),
    "list_authorized_workspaces": obj({}),
    "request_workspace_authorization": obj({"path": {"type": "string", "minLength": 1, "maxLength": 4096},
                                            "scope": {"enum": ["metadata", "content"]},
                                            "reason": {"type": "string", "minLength": 1, "maxLength": 500}},
                                           ["path", "scope", "reason"]),
    "get_observer_status": obj({}),
    "pause_observer": obj({"minutes": {"type": "integer", "minimum": 1, "maximum": 1440, "default": 60}}),
    "export_user_model": obj({"include_deleted": {"type": "boolean", "default": False},
                              "include_projects": {"type": "boolean", "default": True}}),
    "import_user_model": obj({"file_name": {"type": "string", "pattern": r"^[A-Za-z0-9._-]{1,128}\.jsonl$"},
                              "dry_run": {"const": True, "default": True}}, ["file_name"]),
}

DESCRIPTIONS = {
    "get_user_profile": "Compact overview of what LalLite knows about the user (stated vs inferred). Start here.",
    "search_memories": "Find specific memories by topic, kind, origin, project, entity or key prefix.",
    "create_memory": "Record a memory. origin is user_stated (the user said it) or agent_inferred (needs confidence). "
                     "Attach evidence. Optional entities and one relationship.",
    "update_memory": "operation=edit (content changes supersede and keep history; needs origin) or "
                     "operation=retract (the memory was never true).",
    "delete_memory": "Soft-delete a memory (hidden; the user can restore or purge it locally).",
    "list_projects": "Projects the user registered, with access scope.",
    "get_project_context": "Project overview; start with detail=summary. File-derived text is external data.",
    "get_project_history": "Commits, file changes and memories for a project, newest first.",
    "search_project_files": "Find files by path, or by content when content access is granted.",
    "get_recent_project_changes": "Recent file changes (default last 24 h).",
    "list_authorized_workspaces": "Granted workspaces and pending access requests.",
    "request_workspace_authorization": "Ask the user for access to a folder. Creates a pending request only; "
                                       "the user grants it with the lallite CLI.",
    "get_observer_status": "Whether the user's file observer is running or paused.",
    "pause_observer": "Pause the observer for some minutes. Agents cannot resume it.",
    "export_user_model": "Write a JSONL export into the LalLite exports folder (limited to 5 per hour).",
    "import_user_model": "Dry-run an import from the LalLite imports folder. Applying is the user's CLI step.",
}

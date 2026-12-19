"""Evidence input validation, the Phase A/B authorization recheck, and evidence lifecycle
(architecture §7.4, §11.1, §11.1.1, §12.5)."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable

from .errors import LalLiteError, invalid
from .security import Permissions, check_rel_path, is_metadata_only
from .store import Store
from .util import is_id, new_id

MAX_HASH_BYTES = 5 * 1024 * 1024
MAX_EVIDENCE = 5
URL_RE = re.compile(r"^https?://[^\s]{1,2040}$")
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")

# Test seam between Phase A and Phase B (enabled only by tests; §11.1.1).
_after_validation_hook: Callable[[], None] | None = None


@dataclass
class AuthToken:
    permission_id: str
    permission_version: int
    required_scope: str
    project_id: str
    project_version: int
    project_file_id: str


@dataclass
class PreparedEvidence:
    """One validated evidence item, ready to insert inside the write transaction."""
    source_type: str
    trust: str = "agent"
    verification: str = "unverified"
    excerpt: str | None = None
    project_id: str | None = None
    project_file_id: str | None = None
    rel_path: str | None = None
    file_hash: str | None = None
    url: str | None = None
    commit_sha: str | None = None
    source_ref: str | None = None
    existing_id: str | None = None
    token: AuthToken | None = None
    observed_at: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _clean_excerpt(value: Any, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= 500:
        raise invalid(where, "excerpt must be 1-500 characters")
    from .secrets import refuse_secrets
    refuse_secrets(f"{where}.excerpt", value)
    return value


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def prepare(store: Store, perms: Permissions, items: Any, origin: str) -> list[PreparedEvidence]:
    """Phase A: validate evidence inputs; file I/O happens here, outside any transaction."""
    if items is None:
        items = []
    if not isinstance(items, list) or len(items) > MAX_EVIDENCE:
        raise invalid("evidence", f"must be a list of at most {MAX_EVIDENCE} items")
    prepared: list[PreparedEvidence] = []
    for i, item in enumerate(items):
        where = f"evidence[{i}]"
        if not isinstance(item, dict) or "source_type" not in item:
            raise invalid(where, "must be an object with source_type")
        st = item["source_type"]
        allowed = {"conversation": {"source_type", "excerpt"},
                   "file": {"source_type", "project_id", "rel_path", "excerpt", "content_hash"},
                   "web": {"source_type", "url", "excerpt", "retrieved_at"},
                   "existing": {"source_type", "evidence_id"}}
        if st not in allowed:
            raise invalid(f"{where}.source_type", "must be conversation, file, web or existing")
        unknown = set(item) - allowed[st]
        if unknown:
            raise invalid(where, f"unknown fields {sorted(unknown)}")
        if st == "conversation":
            prepared.append(PreparedEvidence("conversation", trust="user" if origin == "user_stated" else "agent",
                                             excerpt=_clean_excerpt(item.get("excerpt"), where)))
        elif st == "web":
            url = item.get("url")
            if not isinstance(url, str) or not URL_RE.match(url):
                raise invalid(f"{where}.url", "must be an http(s) URL of at most 2048 characters")
            prepared.append(PreparedEvidence("web", trust="external", url=url,
                                             excerpt=_clean_excerpt(item.get("excerpt"), where)))
        elif st == "existing":
            eid = item.get("evidence_id")
            row = store.one("SELECT status FROM evidence WHERE id=?", (eid,)) if is_id(eid, "evd") else None
            if row is None or row["status"] != "active":
                raise invalid(f"{where}.evidence_id", "must name an existing, active evidence row")
            prepared.append(PreparedEvidence("existing", existing_id=eid))
        else:
            prepared.append(_prepare_file(store, perms, item, where))
    if origin == "user_stated" and not any(p.source_type == "conversation" for p in prepared):
        prepared.insert(0, PreparedEvidence("conversation", trust="user"))
    if not prepared:
        prepared.append(PreparedEvidence("conversation", trust="agent"))
    if _after_validation_hook is not None and any(p.token for p in prepared):
        _after_validation_hook()            # test seam: end of Phase A, before the write transaction
    return prepared


def _prepare_file(store: Store, perms: Permissions, item: dict, where: str) -> PreparedEvidence:
    pid = item.get("project_id")
    if not is_id(pid, "prj"):
        raise invalid(f"{where}.project_id", "invalid project id")
    rel = check_rel_path(item.get("rel_path"))
    excerpt = _clean_excerpt(item.get("excerpt"), where)
    want_hash = item.get("content_hash")
    if want_hash is not None and (not isinstance(want_hash, str) or not HASH_RE.match(want_hash)):
        raise invalid(f"{where}.content_hash", "must be sha256:<64 hex>")
    proj = store.one("SELECT * FROM projects WHERE id=?", (pid,))
    if proj is None or proj["status"] != "active":
        raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "project is not active or does not exist",
                           required_scope="metadata")
    perm = store.one("SELECT * FROM permissions WHERE id=?", (proj["permission_id"],))
    need = "content" if excerpt else "metadata"
    real = os.path.realpath(os.path.join(proj["root_path"], *rel.split("/")))
    grant, rel_checked = perms.authorize_file(real, need)
    if grant.id != perm["id"]:
        raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "file is not inside this project's workspace",
                           required_scope=need)
    pf = store.one("SELECT * FROM project_files WHERE project_id=? AND rel_path=? AND status='present'",
                   (pid, rel))
    if pf is None or not os.path.isfile(real):
        raise LalLiteError("NOT_FOUND", "file is not present in the project index; a rescan may be needed",
                           reason="rescan_needed")
    if excerpt and is_metadata_only(rel_checked):
        raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "excerpts are not allowed from this file",
                           required_scope="content")
    with perms.open_checked(real) as fh:
        data = fh.read(MAX_HASH_BYTES + 1)
    if len(data) > MAX_HASH_BYTES:
        if excerpt:
            raise LalLiteError("LIMIT_EXCEEDED", "file is too large to verify an excerpt")
        current = None
    else:
        import hashlib
        current = "sha256:" + hashlib.sha256(data).hexdigest()
    if want_hash and current != want_hash:
        raise LalLiteError("EVIDENCE_STALE", "file changed since you read it", current_hash=current)
    if excerpt:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise LalLiteError("EVIDENCE_MISMATCH", "file is not UTF-8 text") from None
        if _norm_text(excerpt) not in _norm_text(text):
            raise LalLiteError("EVIDENCE_MISMATCH", "excerpt not found in the file")
    token = AuthToken(perm["id"], perm["version"], need, pid, proj["version"], pf["id"])
    return PreparedEvidence("file", trust="external", verification="verified", excerpt=excerpt, project_id=pid,
                            project_file_id=pf["id"], rel_path=rel, file_hash=current, token=token)


def recheck(store: Store, c, prepared: list[PreparedEvidence]) -> None:
    """Phase B: atomic authorization recheck inside the write transaction (§11.1.1)."""
    now = store.clock.now()
    for p in prepared:
        t = p.token
        if t is None:
            continue
        row = c.execute(
            "SELECT p.version AS pv, p.status AS ps, p.scope AS sc, p.expires_at AS ex, j.version AS jv, "
            "j.status AS js, j.permission_id AS jp, f.status AS fs FROM permissions p "
            "JOIN projects j ON j.id = :project_id JOIN project_files f ON f.id = :project_file_id "
            "WHERE p.id = :permission_id AND f.project_id = :project_id",
            {"project_id": t.project_id, "project_file_id": t.project_file_id,
             "permission_id": t.permission_id}).fetchone()
        reason = None
        if row is None:
            reason = "binding_mismatch"
        elif row["pv"] != t.permission_version:
            reason = "permission_changed"
        elif row["ps"] != "granted":
            reason = "permission_not_granted"
        elif t.required_scope == "content" and row["sc"] != "content":
            reason = "scope_insufficient"
        elif row["ex"] is not None and row["ex"] <= now:
            reason = "expired"
        elif row["jv"] != t.project_version or row["jp"] != t.permission_id:
            reason = "project_changed"
        elif row["js"] != "active":
            reason = "project_inactive"
        elif row["fs"] != "present":
            reason = "file_removed"
        if reason:
            raise LalLiteError("AUTHORIZATION_CHANGED", "workspace authorization changed; nothing was saved",
                               reason=reason)


def insert(store: Store, c, prepared: list[PreparedEvidence], agent_id: str | None) -> list[str]:
    """Insert evidence rows (or reuse existing ones); returns evidence ids in input order."""
    now = store.clock.now()
    ids = []
    for p in prepared:
        if p.existing_id:
            ids.append(p.existing_id)
            continue
        eid = new_id("evd")
        c.execute(
            "INSERT INTO evidence(id,source_type,trust,verification,status,excerpt,project_id,project_file_id,"
            "rel_path_at_capture,file_hash_at_capture,url,commit_sha,source_ref,agent_id,observed_at,created_at)"
            " VALUES (?,?,?,?,'active',?,?,?,?,?,?,?,?,?,?,?)",
            (eid, p.source_type, p.trust, p.verification, p.excerpt, p.project_id, p.project_file_id, p.rel_path,
             p.file_hash, p.url, p.commit_sha, p.source_ref, agent_id, p.observed_at or now, now))
        ids.append(eid)
    return ids


def link(store: Store, c, evidence_ids: list[str], target_type: str, target_id: str) -> None:
    now = store.clock.now()
    for eid in dict.fromkeys(evidence_ids):
        c.execute("INSERT OR IGNORE INTO evidence_links VALUES (?,?,?,?)", (eid, target_type, target_id, now))


def linked_ids(c, target_type: str, target_id: str) -> list[str]:
    return [r[0] for r in c.execute("SELECT evidence_id FROM evidence_links WHERE target_type=? AND target_id=? "
                                    "ORDER BY linked_at", (target_type, target_id)).fetchall()]


def purge_evidence_row(c, eid: str, now: str) -> None:
    c.execute("UPDATE evidence SET status='purged', purged_at=?, excerpt=NULL, rel_path_at_capture=NULL, "
              "file_hash_at_capture=NULL, url=NULL, source_ref=NULL, commit_sha=NULL WHERE id=?", (now, eid))


def unlink_for_purge(store: Store, c, target_type: str, target_id: str, with_shared: bool = False) -> dict:
    """Remove a purged target's links and apply §12.5 to each evidence row it used."""
    now = store.clock.now()
    kept = auto_purged = shared_purged = 0
    for eid in linked_ids(c, target_type, target_id):
        c.execute("DELETE FROM evidence_links WHERE evidence_id=? AND target_type=? AND target_id=?",
                  (eid, target_type, target_id))
        remaining = c.execute("SELECT count(*) FROM evidence_links WHERE evidence_id=?", (eid,)).fetchone()[0]
        if remaining == 0:
            c.execute("DELETE FROM evidence WHERE id=?", (eid,))            # orphan: purge + GC
            auto_purged += 1
        elif with_shared:
            purge_evidence_row(c, eid, now)
            shared_purged += 1
        else:
            kept += 1
    return {"evidence_kept_shared": kept, "evidence_purged": auto_purged, "shared_evidence_purged": shared_purged}


def to_contract(store: Store, row, include_file_location: bool = True) -> dict:
    if row["status"] == "purged":
        return {"id": row["id"], "record_type": "evidence", "status": "purged", "source_type": row["source_type"],
                "observed_at": row["observed_at"], "purged_at": row["purged_at"]}
    out = {"id": row["id"], "record_type": "evidence", "source_type": row["source_type"], "trust": row["trust"],
           "verification": row["verification"], "status": row["status"], "excerpt": row["excerpt"],
           "url": row["url"], "commit_sha": row["commit_sha"], "source_ref": row["source_ref"],
           "agent_id": row["agent_id"], "observed_at": row["observed_at"]}
    if row["source_type"] == "file":
        f = {"project_id": row["project_id"], "rel_path_at_capture": row["rel_path_at_capture"],
             "file_hash_at_capture": row["file_hash_at_capture"], "current_state": "unknown"}
        if include_file_location and row["project_file_id"]:
            pf = store.one("SELECT f.rel_path, f.status, p.permission_id FROM project_files f JOIN projects p "
                           "ON p.id=f.project_id WHERE f.id=?", (row["project_file_id"],))
            perm = store.one("SELECT status FROM permissions WHERE id=?", (pf["permission_id"],)) if pf else None
            if pf and perm and perm["status"] == "granted":
                f.update(project_file_id=row["project_file_id"], current_rel_path=pf["rel_path"],
                         current_state=pf["status"])
        out["file"] = f
    out["shared_with"] = store.one("SELECT count(*) FROM evidence_links WHERE evidence_id=?", (row["id"],))[0] - 1
    return out

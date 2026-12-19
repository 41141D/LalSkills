"""Path validation, workspace permissions and shared rate limits (architecture §8.4–8.5, §10)."""

from __future__ import annotations

import fnmatch
import math
import os
import re
import stat
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath

from .errors import LalLiteError, invalid
from .store import Store
from .util import fmt, new_id, parse

# --- exclusions (§9.3) -----------------------------------------------------------------------
ALWAYS_EXCLUDED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "env", ".tox", ".mypy_cache",
                        ".pytest_cache", ".ruff_cache", "dist", "build", "target", ".idea"}
ALWAYS_EXCLUDED_FILES = ["*.pyc", "*.pyo", "*.log", "*.tmp", "*.swp", "~$*", ".DS_Store", "Thumbs.db"]
METADATA_ONLY = [".env*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "*credentials*",
                 "*secret*", "*.kdbx", "*.sqlite", "*.db"]
RESERVED_WIN = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.IGNORECASE)

# --- rate limits (§8.4, P13) -----------------------------------------------------------------
PER_AGENT_PER_MIN = 30
GLOBAL_PER_MIN = 60
EXPORTS_PER_HOUR = 5
PENDING_GLOBAL = 5
PENDING_PER_AGENT = 3
REQUEST_TTL = timedelta(days=7)          # OPEN-22 interim
DENIAL_COOLDOWN = timedelta(hours=24)    # OPEN-22 interim


def _norm(path: str) -> str:
    return os.path.normcase(path)


def canonical(path: str, *, must_exist: bool = True, agent: bool = False) -> str:
    """Validate and canonicalise a path (§10.4 steps 1–3). Raises INVALID_INPUT."""
    if not isinstance(path, str) or not path or len(path) > 4096:
        raise invalid("path", "empty or longer than 4096 characters")
    if any(ord(c) < 32 for c in path):
        raise invalid("path", "contains control characters")
    if path.startswith(("\\\\?\\", "\\\\.\\")):
        raise invalid("path", "device paths are not allowed")
    if path.startswith("\\\\") or path.startswith("//"):
        raise invalid("path", "network paths are not allowed")           # OPEN-13 interim
    drive, rest = os.path.splitdrive(path)
    if ":" in rest:
        raise invalid("path", "alternate data streams are not allowed")
    if any(RESERVED_WIN.match(part) for part in Path(rest).parts):
        raise invalid("path", "reserved device name")
    if agent and (path.startswith("~") or "%" in path or "$" in path):
        raise invalid("path", "variables and ~ are not expanded")
    try:
        real = os.path.realpath(path, strict=must_exist)
    except OSError as exc:
        raise invalid("path", "does not exist") from exc
    return real


def check_rel_path(rel_path: str) -> str:
    """Agent-supplied relative paths (§10.4 step 2)."""
    if not isinstance(rel_path, str) or not rel_path or len(rel_path) > 1024:
        raise invalid("rel_path", "empty or too long")
    if rel_path.startswith("/") or "\\" in rel_path or ":" in rel_path or any(ord(c) < 32 for c in rel_path):
        raise invalid("rel_path", "must be relative, use '/', and contain no ':' or control characters")
    parts = rel_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise invalid("rel_path", "empty, '.' or '..' segments are not allowed")
    return rel_path


def refused_root(real: str, data_dir: Path) -> str | None:
    home = os.path.realpath(Path.home())
    norm = _norm(real)
    if Path(real).parent == Path(real) or real in ("/",):
        return "filesystem root"
    if norm == _norm(home):
        return "home directory"                                            # OPEN-12 interim
    system = ["/etc", "/usr", "/bin", "/sbin", "/System", "/Library", "/var", "/boot", "/proc", "/dev"]
    if os.name == "nt":
        win = os.environ.get("SystemRoot", r"C:\Windows")
        system = [win, r"C:\Program Files", r"C:\Program Files (x86)", r"C:\ProgramData"]
    for s in system:
        s_norm = _norm(os.path.realpath(s)) if os.path.exists(s) else _norm(s)
        if norm == s_norm or norm.startswith(s_norm + os.sep):
            return "system directory"
    data = _norm(os.path.realpath(data_dir))
    if norm == data or norm.startswith(data + os.sep) or data.startswith(norm + os.sep):
        return "LalLite data directory"
    return None


def is_excluded(rel_path: str, extra: list[str] | None = None) -> bool:
    parts = PurePosixPath(rel_path).parts
    if any(p in ALWAYS_EXCLUDED_DIRS for p in parts[:-1]) or (parts and parts[0] in ALWAYS_EXCLUDED_DIRS):
        return True
    name = parts[-1] if parts else ""
    if any(fnmatch.fnmatch(name, pat) for pat in ALWAYS_EXCLUDED_FILES):
        return True
    return any(fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(name, pat) for pat in (extra or []))


def is_metadata_only(rel_path: str) -> bool:
    name = PurePosixPath(rel_path).name.lower()
    if rel_path == "config.py":
        return True
    return any(fnmatch.fnmatch(name, pat) for pat in METADATA_ONLY)


@dataclass(frozen=True)
class Grant:
    id: str
    root_path: str
    scope: str
    version: int
    exclusions: list[str]


class Permissions:
    """Workspace permissions. Only the CLI calls grant/deny/revoke (D5, T-SEC-1)."""

    def __init__(self, store: Store) -> None:
        self.s = store

    # ---- reads ----
    def _now(self) -> str:
        return self.s.clock.now()

    def active_grants(self) -> list[Grant]:
        import json
        now = self._now()
        rows = self.s.q("SELECT * FROM permissions WHERE status='granted' AND (expires_at IS NULL OR expires_at > ?)",
                        (now,))
        return [Grant(r["id"], r["root_path"], r["scope"], r["version"], json.loads(r["exclusions_json"]))
                for r in rows]

    def grant_for(self, real_path: str) -> Grant | None:
        best = None
        for g in self.active_grants():
            try:
                common = os.path.commonpath([_norm(real_path), _norm(g.root_path)])
            except ValueError:
                continue
            if common == _norm(g.root_path) and (best is None or len(g.root_path) > len(best.root_path)):
                best = g
        return best

    def authorize_file(self, real_path: str, need: str) -> tuple[Grant, str]:
        """Full use-time check: inside a grant, scope sufficient, not excluded (§10.4 steps 4–5)."""
        g = self.grant_for(real_path)
        if g is None:
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "path is outside every granted workspace",
                               required_scope=need)
        if need == "content" and g.scope != "content":
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "content access is not granted for this workspace",
                               required_scope="content")
        rel = Path(os.path.relpath(real_path, g.root_path)).as_posix()
        if is_excluded(rel, g.exclusions):
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "path is excluded", required_scope=need)
        if need == "content" and is_metadata_only(rel):
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "this file is metadata-only", required_scope=need)
        return g, rel

    @staticmethod
    def open_checked(real_path: str):
        """Open without following a final symlink and confirm identity (§10.4 step 6)."""
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(real_path, flags)
        except OSError as exc:
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "file could not be opened safely") from exc
        st_fd, st_path = os.fstat(fd), os.stat(real_path)
        if (st_fd.st_dev, st_fd.st_ino) != (st_path.st_dev, st_path.st_ino) or not stat.S_ISREG(st_fd.st_mode):
            os.close(fd)
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "file changed identity during access")
        return os.fdopen(fd, "rb")

    # ---- agent request (§8.5) ----
    def request(self, path: str, scope: str, reason: str, agent: str) -> dict:
        if scope not in ("metadata", "content"):
            raise invalid("scope", "must be metadata or content")
        if not isinstance(reason, str) or not 1 <= len(reason) <= 500:
            raise invalid("reason", "1-500 characters required")
        real = canonical(path, agent=True)
        if not os.path.isdir(real):
            raise invalid("path", "must be a directory")
        refusal = refused_root(real, self.s.data_dir)
        if refusal:
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", f"cannot request access to the {refusal}",
                               reason="refused_root")
        actor = f"agent:{agent}"
        with self.s.write() as c:
            now = self._now()
            self._expire(c, now)
            g = self.grant_for(real)
            if g and (g.scope == "content" or scope == "metadata"):
                self.s.audit(actor, "workspace.request", target_type="permission", target_id=g.id, existing=True)
                return {"request_id": g.id, "status": "granted", "existing": True}
            row = c.execute("SELECT * FROM permissions WHERE root_path=? AND scope=? AND status='pending'",
                            (real, scope)).fetchone()
            if row:
                return {"request_id": row["id"], "status": "pending", "existing": True,
                        "cli_command": f"lallite workspace grant {row['id']}"}
            cutoff = fmt(parse(now) - DENIAL_COOLDOWN)
            denied = c.execute("SELECT id FROM permissions WHERE root_path=? AND scope=? AND status='denied' "
                               "AND decided_at > ?", (real, scope, cutoff)).fetchone()
            if denied:
                return {"request_id": denied["id"], "status": "denied", "existing": True}
            total = c.execute("SELECT count(*) FROM permissions WHERE status='pending'").fetchone()[0]
            mine = c.execute("SELECT count(*) FROM permissions WHERE status='pending' AND requested_by=?",
                             (agent,)).fetchone()[0]
            if total >= PENDING_GLOBAL or mine >= PENDING_PER_AGENT:
                self.s.audit(actor, "workspace.request", outcome="denied", reason="pending_cap")
                raise LalLiteError("RATE_LIMITED", "too many pending workspace requests", scope="pending_requests",
                                   retry_after_s=3600)
            check_rate(self.s, actor, c)
            pid = new_id("perm")
            c.execute("INSERT INTO permissions(id,root_path,scope,status,requested_by,request_reason,requested_at)"
                      " VALUES (?,?,?,?,?,?,?)", (pid, real, scope, "pending", agent, reason, now))
            self.s.audit(actor, "workspace.request", target_type="permission", target_id=pid, counts=True)
        return {"request_id": pid, "status": "pending", "existing": False,
                "cli_command": f"lallite workspace grant {pid}"}

    def _expire(self, c, now: str) -> None:
        cutoff = fmt(parse(now) - REQUEST_TTL)
        c.execute("UPDATE permissions SET status='expired', decided_by='system', decided_at=?, version=version+1 "
                  "WHERE status='pending' AND requested_at < ?", (now, cutoff))
        c.execute("UPDATE permissions SET status='expired', decided_by='system', decided_at=?, version=version+1 "
                  "WHERE status='granted' AND expires_at IS NOT NULL AND expires_at <= ?", (now, now))

    # ---- CLI decisions ----
    def grant(self, target: str, scope: str | None = None, expires_at: str | None = None) -> dict:
        now = self._now()
        with self.s.write() as c:
            self._expire(c, now)
            row = c.execute("SELECT * FROM permissions WHERE id=?", (target,)).fetchone()
            if row is None:
                real = canonical(target)
                if not os.path.isdir(real):
                    raise invalid("path", "must be a directory")
                refusal = refused_root(real, self.s.data_dir)
                if refusal:
                    raise LalLiteError("PERMISSION_DENIED", f"refusing to grant the {refusal}")
                pid = new_id("perm")
                c.execute("INSERT INTO permissions(id,root_path,scope,status,requested_by,requested_at,decided_at,"
                          "decided_by,expires_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (pid, real, scope or "metadata", "granted", "cli", now, now, "cli", expires_at))
            else:
                if row["status"] not in ("pending", "denied", "revoked", "expired"):
                    raise LalLiteError("INVALID_STATE", f"permission is {row['status']}", status=row["status"])
                pid = row["id"]
                c.execute("UPDATE permissions SET status='granted', scope=?, decided_at=?, decided_by='cli', "
                          "expires_at=?, version=version+1 WHERE id=? AND version=?",
                          (scope or row["scope"], now, expires_at, pid, row["version"]))
            granted = c.execute("SELECT * FROM permissions WHERE id=?", (pid,)).fetchone()
            # resolve narrower pending requests this grant covers
            for p in c.execute("SELECT id, root_path, scope FROM permissions WHERE status='pending'").fetchall():
                inside = os.path.commonpath([_norm(p["root_path"]), _norm(granted["root_path"])]) == \
                    _norm(granted["root_path"])
                if inside and (granted["scope"] == "content" or p["scope"] == "metadata"):
                    c.execute("UPDATE permissions SET status='granted', decided_at=?, decided_by='cli', "
                              "version=version+1 WHERE id=?", (now, p["id"]))
            self.s.audit("cli", "workspace.grant", target_type="permission", target_id=pid, scope=granted["scope"])
            return dict(granted)

    def _decide(self, pid: str, new_status: str, allowed: tuple[str, ...], action: str) -> dict:
        with self.s.write() as c:
            row = c.execute("SELECT * FROM permissions WHERE id=?", (pid,)).fetchone()
            if row is None:
                raise LalLiteError("NOT_FOUND", "no such permission")
            if row["status"] not in allowed:
                raise LalLiteError("INVALID_STATE", f"permission is {row['status']}", status=row["status"])
            c.execute("UPDATE permissions SET status=?, decided_at=?, decided_by='cli', version=version+1 WHERE id=?",
                      (new_status, self._now(), pid))
            if new_status == "revoked":
                drop_content_index(self.s, c, pid)
            self.s.audit("cli", action, target_type="permission", target_id=pid)
            return dict(c.execute("SELECT * FROM permissions WHERE id=?", (pid,)).fetchone())

    def deny(self, pid: str) -> dict:
        return self._decide(pid, "denied", ("pending",), "workspace.deny")

    def revoke(self, pid: str) -> dict:
        return self._decide(pid, "revoked", ("granted",), "workspace.revoke")

    def set_exclusions(self, pid: str, patterns: list[str]) -> None:
        import json
        with self.s.write() as c:
            c.execute("UPDATE permissions SET exclusions_json=?, version=version+1 WHERE id=?",
                      (json.dumps(patterns), pid))
            self.s.audit("cli", "workspace.exclude", target_type="permission", target_id=pid)

    def listing(self) -> list[dict]:
        with self.s.write() as c:
            self._expire(c, self._now())
        return [dict(r) for r in self.s.q("SELECT * FROM permissions ORDER BY requested_at")]


def drop_content_index(store: Store, c, permission_id: str) -> None:
    """Remove FTS entries of every file under a permission (revoke/downgrade, §6.7)."""
    rows = c.execute("SELECT m.fts_rowid FROM file_fts_map m JOIN project_files f ON f.id=m.project_file_id "
                     "JOIN projects p ON p.id=f.project_id WHERE p.permission_id=?", (permission_id,)).fetchall()
    for r in rows:
        if store.fts_available and store.contentless_delete:
            c.execute("DELETE FROM files_fts WHERE rowid=?", (r["fts_rowid"],))
        c.execute("DELETE FROM file_fts_map WHERE fts_rowid=?", (r["fts_rowid"],))


# --- shared rate limiting (§8.4, §8.4.1) ------------------------------------------------------
def _window(store: Store, c, where: str, params: tuple, seconds: int) -> tuple[int, str | None]:
    cutoff = fmt(parse(store.clock.now()) - timedelta(seconds=seconds))
    row = c.execute(f"SELECT count(*), min(at) FROM audit_log WHERE {where} AND outcome='ok' AND at > ?",
                    (*params, cutoff)).fetchone()
    return row[0], row[1]


def _retry_after(store: Store, oldest: str, seconds: int) -> int:
    remaining = (parse(oldest) + timedelta(seconds=seconds) - parse(store.clock.now())).total_seconds()
    return max(1, math.ceil(remaining))


def check_rate(store: Store, actor: str, c, export: bool = False) -> None:
    """Raise RATE_LIMITED if a counted write would exceed a shared limit. Call inside the write tx."""
    if not actor.startswith("agent:"):
        return
    checks = []
    if export:
        checks.append(("export_global", "action='export.user_model.reserve' AND actor LIKE 'agent:%'", (),
                       3600, EXPORTS_PER_HOUR))
    checks += [("write_per_agent", "actor=? AND counts_toward_limit=1", (actor,), 60, PER_AGENT_PER_MIN),
               ("write_global", "actor LIKE 'agent:%' AND counts_toward_limit=1", (), 60, GLOBAL_PER_MIN)]
    exhausted = []
    for scope, where, params, seconds, limit in checks:
        n, oldest = _window(store, c, where, params, seconds)
        if n >= limit:
            exhausted.append((scope, _retry_after(store, oldest, seconds)))
    if exhausted:
        raise LalLiteError("RATE_LIMITED", "rate limit reached", scope=exhausted[0][0],
                           retry_after_s=max(r for _, r in exhausted))

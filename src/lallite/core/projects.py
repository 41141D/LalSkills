"""Projects, incremental indexing with the FTS identity map, and read-only git
(architecture §6.6, §6.7, §8.3 #6–10, §9.2, §10.5)."""

from __future__ import annotations

import ast
import base64
import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

from . import evidence as ev
from .errors import LalLiteError, invalid
from .security import ALWAYS_EXCLUDED_DIRS, Permissions, is_excluded, is_metadata_only
from .store import Store
from .util import dumps, file_sha256, is_id, new_id

MAX_HASH = 5 * 1024 * 1024
MAX_INDEX = 1024 * 1024
DOC_EXT = {".md", ".rst", ".txt"}
MANIFESTS = {"pyproject.toml", "package.json", "Cargo.toml", "go.mod"}
LANG = {".py": "python", ".js": "javascript", ".ts": "typescript", ".tsx": "typescript", ".jsx": "javascript",
        ".go": "go", ".rs": "rust", ".java": "java", ".c": "c", ".h": "c", ".cpp": "cpp", ".cs": "csharp",
        ".rb": "ruby", ".php": "php", ".kt": "kotlin", ".swift": "swift", ".sh": "shell", ".vhd": "vhdl",
        ".vhdl": "vhdl", ".sql": "sql", ".r": "r", ".m": "matlab", ".ipynb": "notebook"}
GIT_ALLOWED = {"rev-parse", "log", "status", "diff", "check-ignore", "ls-files", "cat-file"}


# ------------------------------------------------------------------ git (read-only)
def git(root: str, *args: str, stdin: str | None = None) -> str | None:
    if args[0] not in GIT_ALLOWED or shutil.which("git") is None:
        return None
    env = {"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
           "HOME": os.environ.get("HOME", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
    try:
        res = subprocess.run(["git", "-c", "core.pager=cat", "-c", "core.fsmonitor=false",
                              "-c", "safe.directory=" + root, *args],
                             cwd=root, input=stdin, capture_output=True, text=True, timeout=10, env=env, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout if res.returncode in (0, 1) else None


def git_ignored(root: str, rels: list[str]) -> set[str]:
    if not rels or not os.path.isdir(os.path.join(root, ".git")):
        return set()
    out = git(root, "check-ignore", "--stdin", stdin="\n".join(rels))
    return set(out.splitlines()) if out else set()


# ------------------------------------------------------------------ extraction (§6.6)
def classify(rel: str) -> tuple[str, str | None]:
    p = PurePosixPath(rel)
    ext = p.suffix.lower()
    if p.name in MANIFESTS or p.name.startswith("requirements") and ext == ".txt":
        return "manifest", None
    if ext in DOC_EXT or p.name.lower().startswith("readme"):
        return "doc", None
    if ext in LANG:
        return "source", LANG[ext]
    if ext in {".toml", ".yaml", ".yml", ".ini", ".cfg", ".json"}:
        return "config", None
    if ext in {".csv", ".tsv", ".parquet", ".xlsx"}:
        return "data", None
    return "other", None


def extract(rel: str, kind: str, text: str) -> dict | None:
    name = PurePosixPath(rel).name
    try:
        if kind == "doc":
            heads = [m.group(2).strip() for m in re.finditer(r"^(#{1,6})\s+(.+)$", text, re.M)][:50]
            paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip() and not p.lstrip().startswith("#")]
            return {"headings": heads, "first_paragraph": paras[0][:500] if paras else None}
        if kind == "manifest":
            if name == "pyproject.toml":
                d = tomllib.loads(text).get("project", {})
                return {"name": d.get("name"), "version": d.get("version"),
                        "dependencies": [re.split(r"[<>=!~;\[ ]", x)[0] for x in d.get("dependencies", [])],
                        "scripts": sorted(d.get("scripts", {}))}
            if name == "package.json":
                d = json.loads(text)
                return {"name": d.get("name"), "version": d.get("version"),
                        "dependencies": sorted({**d.get("dependencies", {}), **d.get("devDependencies", {})}),
                        "scripts": sorted(d.get("scripts", {}))}
            if name == "Cargo.toml":
                d = tomllib.loads(text)
                return {"name": d.get("package", {}).get("name"), "version": d.get("package", {}).get("version"),
                        "dependencies": sorted(d.get("dependencies", {}))}
            if name == "go.mod":
                m = re.search(r"^module\s+(\S+)", text, re.M)
                return {"name": m.group(1) if m else None,
                        "dependencies": re.findall(r"^\s*([\w./-]+)\s+v[\d.]+", text, re.M)}
            return {"dependencies": [re.split(r"[<>=!~;\[ ]", ln.strip())[0] for ln in text.splitlines()
                                     if ln.strip() and not ln.startswith(("#", "-"))]}
        if kind == "source" and rel.endswith(".py"):
            tree = ast.parse(text)
            doc = ast.get_docstring(tree)
            return {"docstring": doc.splitlines()[0] if doc else None,
                    "symbols": [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                                             ast.ClassDef))][:100],
                    "lines": text.count("\n") + 1}
        if kind == "source":
            return {"lines": text.count("\n") + 1}
    except (ValueError, SyntaxError, tomllib.TOMLDecodeError, json.JSONDecodeError, RecursionError):
        return None
    return None


class Projects:
    def __init__(self, store: Store, perms: Permissions) -> None:
        self.s = store
        self.perms = perms

    # ------------------------------------------------------------ registry
    def register(self, path: str, name: str | None = None) -> str:
        real = os.path.realpath(path)
        grant = self.perms.grant_for(real)
        if grant is None:
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "grant access to this folder first "
                               "(lallite workspace grant <path>)")
        existing = self.s.one("SELECT id FROM projects WHERE root_path=? AND status='active'", (real,))
        if existing:
            return existing["id"]
        now = self.s.clock.now()
        pid, eid = new_id("prj"), new_id("ent")
        name = name or Path(real).name
        with self.s.write() as c:
            c.execute("INSERT INTO entities(id,type,name,origin,confidence,status,created_at,updated_at) "
                      "VALUES (?,?,?,'user_stated',1.0,'active',?,?)", (eid, "project", name, now, now))
            ids = ev.insert(self.s, c, [ev.PreparedEvidence("cli", trust="user", verification="verified")], "cli")
            ev.link(self.s, c, ids, "entity", eid)
            vcs = "git" if os.path.isdir(os.path.join(real, ".git")) else "none"
            c.execute("INSERT INTO projects(id,entity_id,permission_id,name,root_path,vcs,status,created_at,updated_at)"
                      " VALUES (?,?,?,?,?,?,'active',?,?)", (pid, eid, grant.id, name, real, vcs, now, now))
            c.execute("INSERT OR IGNORE INTO observer_state(permission_id) VALUES (?)", (grant.id,))
            self.s.audit("cli", "project.add", target_type="project", target_id=pid)
        return pid

    def _project(self, pid: Any, need: str = "metadata"):
        if not is_id(pid, "prj"):
            raise invalid("project_id", "invalid project id")
        row = self.s.one("SELECT * FROM projects WHERE id=?", (pid,))
        if row is None or row["status"] in ("deleted", "purged"):
            raise LalLiteError("NOT_FOUND", "project not found")
        perm = self.s.one("SELECT * FROM permissions WHERE id=?", (row["permission_id"],))
        now = self.s.clock.now()
        if perm["status"] != "granted" or (perm["expires_at"] and perm["expires_at"] <= now):
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "access to this project is not granted",
                               required_scope=need)
        if need == "content" and perm["scope"] != "content":
            raise LalLiteError("WORKSPACE_NOT_AUTHORIZED", "content access is not granted", required_scope="content")
        return row, perm

    def permitted_projects(self) -> list:
        now = self.s.clock.now()
        return self.s.q("SELECT p.*, x.scope AS perm_scope FROM projects p JOIN permissions x ON x.id=p.permission_id "
                        "WHERE p.status='active' AND x.status='granted' AND (x.expires_at IS NULL OR x.expires_at > ?)",
                        (now,))

    def list(self, args: dict) -> dict:
        unknown = set(args) - {"status", "limit", "cursor"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        status = args.get("status", "active")
        if status not in ("active", "archived"):
            raise invalid("status", "active or archived")
        limit, offset = _page(args)
        rows = self.s.q("SELECT p.*, x.scope AS perm_scope, x.status AS perm_status FROM projects p JOIN permissions x "
                        "ON x.id=p.permission_id WHERE p.status=? ORDER BY p.updated_at DESC LIMIT ? OFFSET ?",
                        (status, limit + 1, offset))
        items = [{"id": r["id"], "name": r["name"], "vcs": r["vcs"], "root_name": Path(r["root_path"]).name,
                  "permission_scope": r["perm_scope"] if r["perm_status"] == "granted" else None,
                  "last_activity_at": r["last_scanned_at"] or r["updated_at"],
                  "file_count": self.s.one("SELECT count(*) FROM project_files WHERE project_id=? AND "
                                           "status='present'", (r["id"],))[0]} for r in rows[:limit]]
        return {"items": items, "next_cursor": _cursor(offset + limit) if len(rows) > limit else None}

    # ------------------------------------------------------------ indexing (§6.7)
    def scan(self, pid: str) -> dict:
        """Reconcile the whole project with disk: metadata always, content per scope."""
        row, perm = self._project(pid)
        root = row["root_path"]
        exclusions = json.loads(perm["exclusions_json"])
        on_disk: dict[str, os.stat_result] = {}
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [d for d in dirnames if d not in ALWAYS_EXCLUDED_DIRS
                           and not os.path.islink(os.path.join(dirpath, d))]
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                if os.path.islink(full):
                    continue
                rel = Path(os.path.relpath(full, root)).as_posix()
                if is_excluded(rel, exclusions):
                    continue
                try:
                    on_disk[rel] = os.stat(full)
                except OSError:
                    continue
        ignored = git_ignored(root, list(on_disk))
        for rel in ignored:
            on_disk.pop(rel, None)
        known = {r["rel_path"]: r for r in self.s.q("SELECT * FROM project_files WHERE project_id=? AND "
                                                    "status='present'", (pid,))}
        changed = [rel for rel, st in on_disk.items()
                   if rel not in known or known[rel]["size_bytes"] != st.st_size or known[rel]["mtime_ns"] !=
                   st.st_mtime_ns]
        removed = [rel for rel in known if rel not in on_disk]
        stats = self._apply(row, perm, changed, removed, on_disk)
        with self.s.write() as c:
            c.execute("UPDATE projects SET last_scanned_at=?, updated_at=? WHERE id=?",
                      (self.s.clock.now(), self.s.clock.now(), pid))
            c.execute("UPDATE observer_state SET last_reconcile_at=?, needs_rescan=0 WHERE permission_id=?",
                      (self.s.clock.now(), perm["id"]))
        return {"files": len(on_disk), **stats}

    def index_paths(self, pid: str, rels: Iterable[str], moves: Iterable[tuple[str, str]] = ()) -> dict:
        """Incremental update for specific paths (observer batches)."""
        row, perm = self._project(pid)
        exclusions = json.loads(perm["exclusions_json"])
        changed, removed, stats_map = [], [], {}
        for rel in set(rels) | {d for _, d in moves} | {s for s, _ in moves}:
            full = os.path.join(row["root_path"], *rel.split("/"))
            if is_excluded(rel, exclusions) or os.path.islink(full) or not os.path.isfile(full):
                removed.append(rel)
            else:
                stats_map[rel] = os.stat(full)
                changed.append(rel)
        ign = git_ignored(row["root_path"], changed)
        changed = [r for r in changed if r not in ign]
        removed += list(ign)
        return self._apply(row, perm, changed, removed, stats_map, explicit_moves=list(moves))

    def _read(self, root: str, rel: str) -> bytes | None:
        full = os.path.join(root, *rel.split("/"))
        try:
            with self.perms.open_checked(os.path.realpath(full)) as fh:
                data = fh.read(MAX_HASH + 1)
        except (LalLiteError, OSError):
            return None
        return data if len(data) <= MAX_HASH else None

    def _apply(self, row, perm, changed: list[str], removed: list[str], st: dict, explicit_moves=()) -> dict:
        root, pid = row["root_path"], row["id"]
        content_scope = perm["scope"] == "content"
        prepared = {}
        for rel in changed:                                 # file I/O outside the transaction
            kind, lang = classify(rel)
            data = self._read(root, rel)
            digest = None if data is None else "sha256:" + __import__("hashlib").sha256(data).hexdigest()
            text = None
            meta_only = is_metadata_only(rel)
            if data is not None and not meta_only and len(data) <= MAX_INDEX and b"\0" not in data[:8192]:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = None
            extracted = None
            if text is not None and (content_scope or kind == "manifest"):
                extracted = extract(rel, kind, text)
            prepared[rel] = (kind, lang, digest, text if content_scope else None, extracted)
        head = (git(root, "rev-parse", "HEAD") or "").strip() or None
        counts = {"added": 0, "modified": 0, "deleted": 0, "renamed": 0}
        now = self.s.clock.now()
        with self.s.write() as c:
            # rename detection: explicit moves, then unique hash matches between removed and added
            moves = list(explicit_moves)
            known_removed = {r: c.execute("SELECT * FROM project_files WHERE project_id=? AND rel_path=? AND "
                                          "status='present'", (pid, r)).fetchone() for r in removed}
            added = [r for r in changed if not c.execute("SELECT 1 FROM project_files WHERE project_id=? AND "
                                                         "rel_path=? AND status='present'", (pid, r)).fetchone()]
            if not moves:
                by_hash: dict[str, list[str]] = {}
                for r, krow in known_removed.items():
                    if krow and krow["content_hash"]:
                        by_hash.setdefault(krow["content_hash"], []).append(r)
                for r in added:
                    h = prepared[r][2]
                    if h and len(by_hash.get(h, [])) == 1 and sum(prepared[a][2] == h for a in added) == 1:
                        moves.append((by_hash[h][0], r))
            for src, dst in moves:
                krow = c.execute("SELECT * FROM project_files WHERE project_id=? AND rel_path=? AND status='present'",
                                 (pid, src)).fetchone()
                if krow is None or dst not in prepared or prepared[dst][2] != krow["content_hash"]:
                    continue
                c.execute("DELETE FROM project_files WHERE project_id=? AND rel_path=? AND status='deleted'",
                          (pid, dst))
                c.execute("UPDATE project_files SET rel_path=?, mtime_ns=?, last_seen_at=? WHERE id=?",
                          (dst, st[dst].st_mtime_ns, now, krow["id"]))
                c.execute("INSERT INTO file_snapshots VALUES (?,?,?,?,?,?,?,?,?)",
                          (new_id("snp"), krow["id"], "renamed", src, krow["content_hash"], krow["size_bytes"],
                           st[dst].st_mtime_ns, head, now))
                removed = [r for r in removed if r != src]
                changed = [r for r in changed if r != dst]
                counts["renamed"] += 1
            for rel in changed:
                kind, lang, digest, text, extracted = prepared[rel]
                krow = c.execute("SELECT * FROM project_files WHERE project_id=? AND rel_path=?", (pid, rel)).fetchone()
                size, mtime = st[rel].st_size, st[rel].st_mtime_ns
                if krow and krow["status"] == "present" and krow["content_hash"] == digest and digest:
                    c.execute("UPDATE project_files SET mtime_ns=?, size_bytes=?, last_seen_at=? WHERE id=?",
                              (mtime, size, now, krow["id"]))
                    continue
                if krow is None:
                    fid = new_id("pfl")
                    c.execute("INSERT INTO project_files(id,project_id,rel_path,kind,language,size_bytes,mtime_ns,"
                              "content_hash,extract_json,status,first_seen_at,last_seen_at) "
                              "VALUES (?,?,?,?,?,?,?,?,?,'present',?,?)",
                              (fid, pid, rel, kind, lang, size, mtime, digest,
                               dumps(extracted) if extracted else None, now, now))
                    change = "added"
                else:
                    fid = krow["id"]
                    change = "added" if krow["status"] == "deleted" else "modified"
                    c.execute("UPDATE project_files SET kind=?, language=?, size_bytes=?, mtime_ns=?, content_hash=?,"
                              " extract_json=?, status='present', last_seen_at=? WHERE id=?",
                              (kind, lang, size, mtime, digest, dumps(extracted) if extracted else None, now, fid))
                self._fts_drop(c, fid)
                if text is not None and self.s.fts_available and digest:
                    c.execute("INSERT INTO file_fts_map(project_file_id, indexed_hash, indexed_at) VALUES (?,?,?)",
                              (fid, digest, now))
                    rowid = c.execute("SELECT fts_rowid FROM file_fts_map WHERE project_file_id=?",
                                      (fid,)).fetchone()[0]
                    c.execute("INSERT INTO files_fts(rowid, body) VALUES (?,?)", (rowid, rel + "\n" + text))
                c.execute("INSERT INTO file_snapshots VALUES (?,?,?,?,?,?,?,?,?)",
                          (new_id("snp"), fid, change, None, digest, size, mtime, head, now))
                counts[change] += 1
            for rel in removed:
                krow = c.execute("SELECT * FROM project_files WHERE project_id=? AND rel_path=? AND status='present'",
                                 (pid, rel)).fetchone()
                if krow is None:
                    continue
                self._fts_drop(c, krow["id"])
                c.execute("UPDATE project_files SET status='deleted', last_seen_at=? WHERE id=?", (now, krow["id"]))
                c.execute("INSERT INTO file_snapshots VALUES (?,?,?,?,?,?,?,?,?)",
                          (new_id("snp"), krow["id"], "deleted", None, krow["content_hash"], krow["size_bytes"],
                           krow["mtime_ns"], head, now))
                counts["deleted"] += 1
        return counts

    def _fts_drop(self, c, fid: str) -> None:
        old = c.execute("SELECT fts_rowid FROM file_fts_map WHERE project_file_id=?", (fid,)).fetchone()
        if old:
            if self.s.fts_available and self.s.contentless_delete:
                c.execute("DELETE FROM files_fts WHERE rowid=?", (old[0],))
            c.execute("DELETE FROM file_fts_map WHERE fts_rowid=?", (old[0],))

    def compact_index(self) -> dict:
        """stale_filter mode: rebuild files_fts from live, still-authorized files (§6.7)."""
        if not self.s.fts_available:
            return {"rebuilt": 0}
        live = self.s.q("SELECT f.*, p.root_path, p.id AS pid FROM file_fts_map m JOIN project_files f ON "
                        "f.id=m.project_file_id JOIN projects p ON p.id=f.project_id WHERE f.status='present'")
        texts = []
        for r in live:
            try:
                _, perm = self._project(r["pid"], "content")
            except LalLiteError:
                continue
            data = self._read(r["root_path"], r["rel_path"])
            if data is not None:
                try:
                    texts.append((r["id"], r["rel_path"], data.decode("utf-8"),
                                  "sha256:" + __import__("hashlib").sha256(data).hexdigest()))
                except UnicodeDecodeError:
                    pass
        now = self.s.clock.now()
        with self.s.write() as c:
            c.execute("INSERT INTO files_fts(files_fts) VALUES('delete-all')")
            c.execute("DELETE FROM file_fts_map")
            for fid, rel, text, digest in texts:
                c.execute("INSERT INTO file_fts_map(project_file_id, indexed_hash, indexed_at) VALUES (?,?,?)",
                          (fid, digest, now))
                rowid = c.execute("SELECT fts_rowid FROM file_fts_map WHERE project_file_id=?", (fid,)).fetchone()[0]
                c.execute("INSERT INTO files_fts(rowid, body) VALUES (?,?)", (rowid, rel + "\n" + text))
        return {"rebuilt": len(texts)}

    # ------------------------------------------------------------ agent-facing reads
    def context(self, args: dict) -> dict:
        unknown = set(args) - {"project_id", "detail", "max_files"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        detail = args.get("detail", "summary")
        if detail not in ("summary", "standard", "full"):
            raise invalid("detail", "summary, standard or full")
        max_files = args.get("max_files", 50)
        if not isinstance(max_files, int) or isinstance(max_files, bool) or not 1 <= max_files <= 200:
            raise invalid("max_files", "integer 1-200")
        row, perm = self._project(args.get("project_id"))
        pid = row["id"]
        files = self.s.q("SELECT * FROM project_files WHERE project_id=? AND status='present' ORDER BY rel_path", (pid,))
        manifests = [{"path": f["rel_path"], **(json.loads(f["extract_json"]) if f["extract_json"] else {})}
                     for f in files if f["kind"] == "manifest"]
        readme = next((f for f in files if PurePosixPath(f["rel_path"]).name.lower().startswith("readme")
                       and "/" not in f["rel_path"]), None)
        langs: dict[str, int] = {}
        for f in files:
            if f["language"]:
                langs[f["language"]] = langs.get(f["language"], 0) + 1
        top = sorted({f["rel_path"].split("/")[0] + ("/" if "/" in f["rel_path"] else "") for f in files})
        out: dict[str, Any] = {
            "id": pid, "name": row["name"], "vcs": row["vcs"], "permission_scope": perm["scope"],
            "file_count": len(files), "languages": langs, "manifests": manifests, "top_level": top[:100],
            "description": (json.loads(readme["extract_json"]).get("first_paragraph")
                            if readme and readme["extract_json"] else None),
            "recent_commits": self._commits(row, limit=5),
            "memories": [{"id": m["id"], "content": m["content"], "origin": m["origin"]} for m in self.s.q(
                "SELECT * FROM memories WHERE project_id=? AND status='active' ORDER BY updated_at DESC LIMIT 10",
                (pid,))],
            "trust": "external",
        }
        if detail in ("standard", "full"):
            out["doc_headings"] = {f["rel_path"]: json.loads(f["extract_json"]).get("headings", [])
                                   for f in files if f["kind"] == "doc" and f["extract_json"]}
        if detail == "full":
            out["files"] = [{"rel_path": f["rel_path"], "kind": f["kind"], "language": f["language"],
                             "size_bytes": f["size_bytes"],
                             "extract": json.loads(f["extract_json"]) if f["extract_json"] else None}
                            for f in files[:max_files]]
        return out

    def _commits(self, row, limit: int = 20, since: str | None = None, until: str | None = None) -> list[dict]:
        if row["vcs"] != "git":
            return []
        args = ["log", f"-n{limit}", "--format=%H%x1f%aI%x1f%s"]
        if since:
            args.append(f"--since={since}")
        if until:
            args.append(f"--until={until}")
        out = git(row["root_path"], *args) or ""
        commits = []
        for line in out.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 3:
                commits.append({"sha": parts[0], "at": parts[1], "summary": parts[2][:200]})
        return commits

    def history(self, args: dict) -> dict:
        unknown = set(args) - {"project_id", "since", "until", "kinds", "limit", "cursor"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        kinds = args.get("kinds") or ["commit", "file_change", "memory"]
        if not isinstance(kinds, list) or any(k not in ("commit", "file_change", "memory") for k in kinds):
            raise invalid("kinds", "subset of commit, file_change, memory")
        row, _ = self._project(args.get("project_id"))
        limit, offset = _page(args)
        since, until = args.get("since"), args.get("until")
        events = []
        if "commit" in kinds:
            events += [{"at": c["at"], "kind": "commit", "ref": c["sha"], "summary": c["summary"]}
                       for c in self._commits(row, limit=200, since=since, until=until)]
        if "file_change" in kinds:
            for s in self.s.q("SELECT s.*, f.rel_path FROM file_snapshots s JOIN project_files f ON "
                              "f.id=s.project_file_id WHERE f.project_id=? ORDER BY s.observed_at DESC LIMIT 500",
                              (row["id"],)):
                events.append({"at": s["observed_at"], "kind": "file_change", "ref": s["project_file_id"],
                               "summary": f"{s['change_type']} {s['rel_path']}" +
                                          (f" (from {s['previous_rel_path']})" if s["previous_rel_path"] else "")})
        if "memory" in kinds:
            for m in self.s.q("SELECT * FROM memories WHERE project_id=? AND status IN ('active','superseded') "
                              "ORDER BY created_at DESC LIMIT 200", (row["id"],)):
                events.append({"at": m["created_at"], "kind": "memory", "ref": m["id"], "summary": m["content"]})
        events = [e for e in events if (not since or e["at"] >= since) and (not until or e["at"] <= until)]
        events.sort(key=lambda e: e["at"], reverse=True)
        page = events[offset: offset + limit]
        return {"events": page, "next_cursor": _cursor(offset + limit) if len(events) > offset + limit else None}

    def recent_changes(self, args: dict, observer_running: bool) -> dict:
        unknown = set(args) - {"project_id", "since", "limit"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        from datetime import timedelta
        from .util import fmt, parse
        since = args.get("since") or fmt(parse(self.s.clock.now()) - timedelta(hours=24))
        limit, _ = _page(args)
        projects = [self._project(args["project_id"])[0]] if args.get("project_id") else self.permitted_projects()
        ids = [p["id"] for p in projects]
        if not ids:
            return {"changes": [], "observer_running": observer_running}
        rows = self.s.q("SELECT s.*, f.rel_path, f.project_id FROM file_snapshots s JOIN project_files f ON "
                        f"f.id=s.project_file_id WHERE f.project_id IN ({','.join('?' * len(ids))}) AND "
                        "s.observed_at >= ? ORDER BY s.observed_at DESC LIMIT ?", (*ids, since, limit))
        return {"changes": [{"project_id": r["project_id"], "project_file_id": r["project_file_id"],
                             "rel_path": r["rel_path"], "change_type": r["change_type"],
                             "previous_rel_path": r["previous_rel_path"], "observed_at": r["observed_at"],
                             "git_head": r["git_head"]} for r in rows], "observer_running": observer_running}

    def search_files(self, args: dict) -> dict:
        unknown = set(args) - {"query", "project_id", "path_glob", "mode", "limit"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        query, mode = args.get("query"), args.get("mode", "path")
        if not isinstance(query, str) or not 1 <= len(query) <= 200:
            raise invalid("query", "1-200 characters")
        if mode not in ("path", "content"):
            raise invalid("mode", "path or content")
        glob = args.get("path_glob")
        if glob is not None and (not isinstance(glob, str) or len(glob) > 256 or glob.startswith("/") or ".." in glob):
            raise invalid("path_glob", "relative glob without '..'")
        limit, _ = _page(args)
        warnings = []
        if args.get("project_id"):
            targets = [self._project(args["project_id"], "content" if mode == "content" else "metadata")]
        else:
            targets = []
            for p in self.permitted_projects():
                if mode == "content" and p["perm_scope"] != "content":
                    warnings.append(f"skipped {p['name']}: no content access")
                    continue
                targets.append((p, None))
        import fnmatch
        items = []
        if mode == "path":
            for proj, _ in targets:
                for f in self.s.q("SELECT * FROM project_files WHERE project_id=? AND status='present' AND rel_path "
                                  "LIKE ? ESCAPE '\\' ORDER BY length(rel_path) LIMIT ?",
                                  (proj["id"], "%" + query.replace("%", "\\%").replace("_", "\\_") + "%", limit * 4)):
                    if glob and not fnmatch.fnmatch(f["rel_path"], glob):
                        continue
                    items.append({"project_id": proj["id"], "project_file_id": f["id"], "rel_path": f["rel_path"],
                                  "kind": f["kind"], "language": f["language"], "score": 1.0})
        else:
            if not self.s.fts_available:
                raise LalLiteError("LIMIT_EXCEEDED", "content search is unavailable (no FTS5)")
            fts_q = " ".join(f'"{t}"' for t in re.findall(r"\w+", query)) or '""'
            ids = [p["id"] for p, _ in targets]
            if not ids:
                return {"data": {"items": []}, "warnings": warnings}
            rows = self.s.q(
                "SELECT f.*, m.indexed_hash, p.root_path, bm25(files_fts) AS score FROM files_fts JOIN file_fts_map m "
                "ON m.fts_rowid = files_fts.rowid JOIN project_files f ON f.id=m.project_file_id JOIN projects p ON "
                f"p.id=f.project_id WHERE files_fts MATCH ? AND f.status='present' AND p.id IN "
                f"({','.join('?' * len(ids))}) ORDER BY score LIMIT ?", (fts_q, *ids, limit * 2))
            for r in rows:
                if glob and not fnmatch.fnmatch(r["rel_path"], glob):
                    continue
                item = {"project_id": r["project_id"], "project_file_id": r["id"], "rel_path": r["rel_path"],
                        "kind": r["kind"], "language": r["language"], "score": round(-r["score"], 4)}
                real = os.path.realpath(os.path.join(r["root_path"], *r["rel_path"].split("/")))
                try:
                    self.perms.authorize_file(real, "content")
                    data = self._read(r["root_path"], r["rel_path"])
                except LalLiteError:
                    continue
                if data is None:
                    continue
                digest = "sha256:" + __import__("hashlib").sha256(data).hexdigest()
                if digest != r["indexed_hash"]:
                    item["stale"] = True
                else:
                    text = data.decode("utf-8", errors="replace")
                    tok = re.findall(r"\w+", query)
                    pos = min((text.lower().find(t.lower()) for t in tok if text.lower().find(t.lower()) >= 0),
                              default=0)
                    item["external_content"] = {"snippet": text[max(0, pos - 100): pos + 200], "trust": "external"}
                items.append(item)
        return {"data": {"items": items[:limit]}, "warnings": warnings}


def _page(args: dict) -> tuple[int, int]:
    limit = args.get("limit", 10)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise invalid("limit", "integer 1-50")
    offset = 0
    if args.get("cursor"):
        try:
            offset = int(base64.urlsafe_b64decode(str(args["cursor"]).encode()).decode())
        except Exception:
            raise invalid("cursor", "invalid cursor") from None
    return limit, offset


def _cursor(n: int) -> str:
    return base64.urlsafe_b64encode(str(n).encode()).decode()

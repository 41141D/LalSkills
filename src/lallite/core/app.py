"""Facade used by the MCP server and the CLI. Maps the 16 agent tools to core operations,
returns the success envelope, and audits refusals (architecture §8.1–8.3)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from . import portability, user_model
from .errors import LalLiteError, invalid
from .graph import Graph
from .memory import Memories
from .projects import Projects
from .security import Permissions
from .store import Store
from .util import Clock, fmt, parse

HEARTBEAT_STALE_S = 30
TOOLS = ("get_user_profile", "search_memories", "create_memory", "update_memory", "delete_memory", "list_projects",
         "get_project_context", "get_project_history", "search_project_files", "get_recent_project_changes",
         "list_authorized_workspaces", "request_workspace_authorization", "get_observer_status", "pause_observer",
         "export_user_model", "import_user_model")


class LalLite:
    def __init__(self, data_dir: Path | str | None = None, clock: Clock | None = None) -> None:
        self.store = Store(data_dir, clock)
        self.perms = Permissions(self.store)
        self.memories = Memories(self.store, self.perms)
        self.graph = Graph(self.store, self.memories)
        self.projects = Projects(self.store, self.perms)

    def close(self) -> None:
        self.store.close()

    # ------------------------------------------------------------------ observer status
    def observer_status(self) -> dict:
        path = self.store.data_dir / "observer.status.json"
        import importlib.util
        try:
            installed = importlib.util.find_spec("watchdog") is not None
        except (ImportError, ValueError):
            installed = False
        status: dict[str, Any] = {"installed": installed, "running": False, "paused_until": None, "pid": None,
                                  "started_at": None, "workspaces": [], "queue_depth": 0}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                fresh = time.time() - data.get("heartbeat_epoch", 0) < HEARTBEAT_STALE_S
                status.update({k: data.get(k) for k in ("pid", "started_at", "queue_depth")})
                status["running"] = fresh and data.get("state") in ("running", "paused", "reconciling")
            except (OSError, ValueError):
                pass
        paused = self.store.get_setting("observer.paused_until")
        status["paused_until"] = paused if paused and paused > self.store.clock.now() else None
        status["workspaces"] = [{"permission_id": r["permission_id"], "watcher_mode": r["watcher_mode"],
                                 "last_event_at": r["last_event_at"], "needs_rescan": bool(r["needs_rescan"]),
                                 "last_error": r["last_error"]} for r in self.store.q("SELECT * FROM observer_state")]
        status.update(sqlite_version=__import__("sqlite3").sqlite_version, fts_mode=self.store.fts_mode,
                      files_fts_mode=self.store.files_fts_mode)
        return status

    # ------------------------------------------------------------------ tool dispatch
    def call(self, tool: str, args: dict | None, agent_id: str) -> dict:
        """Run one agent tool. Returns {"ok": True, "data", "warnings"} or {"ok": False, "error"}."""
        args = dict(args or {})
        actor = f"agent:{agent_id}"
        handler: Callable[[dict, str, str], Any] | None = getattr(self, f"_t_{tool}", None)
        if tool not in TOOLS or handler is None:
            return {"ok": False, "error": LalLiteError("INVALID_INPUT", f"unknown tool {tool}", field="tool",
                                                       reason="unknown").to_dict()}
        try:
            result = handler(args, actor, agent_id)
        except LalLiteError as exc:
            if exc.code in ("RATE_LIMITED", "AUTHORIZATION_CHANGED", "PERMISSION_DENIED",
                            "WORKSPACE_NOT_AUTHORIZED"):
                try:
                    with self.store.write():
                        self.store.audit(actor, f"tool.{tool}", outcome="denied", code=exc.code,
                                         reason=exc.details.get("reason") or exc.details.get("scope"))
                except LalLiteError:
                    pass
            return {"ok": False, "error": exc.to_dict()}
        except Exception as exc:                                    # never leak internals
            ref = f"err-{int(time.time())}"
            log = self.store.data_dir / "logs" / "errors.log"
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(f"{ref} {tool} {type(exc).__name__}: {exc}\n")
            return {"ok": False, "error": LalLiteError("INTERNAL", "internal error", ref=ref).to_dict()}
        if isinstance(result, dict) and "data" in result and "warnings" in result:
            return {"ok": True, **result}
        return {"ok": True, "data": result, "warnings": []}

    # ------------------------------------------------------------------ the 16 tools
    def _t_get_user_profile(self, a, actor, agent):
        return user_model.profile(self.store, a)

    def _t_search_memories(self, a, actor, agent):
        return self.memories.search(a, agent=True)

    def _t_create_memory(self, a, actor, agent):
        return self.memories.create(a, actor=actor, agent_id=agent)

    def _t_update_memory(self, a, actor, agent):
        return self.memories.update(a, actor=actor, agent_id=agent)

    def _t_delete_memory(self, a, actor, agent):
        return self.memories.delete(a, actor=actor)

    def _t_list_projects(self, a, actor, agent):
        return self.projects.list(a)

    def _t_get_project_context(self, a, actor, agent):
        return self.projects.context(a)

    def _t_get_project_history(self, a, actor, agent):
        return self.projects.history(a)

    def _t_search_project_files(self, a, actor, agent):
        return self.projects.search_files(a)

    def _t_get_recent_project_changes(self, a, actor, agent):
        return self.projects.recent_changes(a, self.observer_status()["running"])

    def _t_list_authorized_workspaces(self, a, actor, agent):
        if a:
            raise invalid(sorted(a)[0], "unknown field")
        rows = self.perms.listing()
        ws = [{"permission_id": r["id"], "root_name": Path(r["root_path"]).name, "scope": r["scope"],
               "status": r["status"], "expires_at": r["expires_at"]} for r in rows
              if r["status"] in ("granted", "revoked", "expired")]
        pend = [{"request_id": r["id"], "root_name": Path(r["root_path"]).name, "scope": r["scope"],
                 "status": r["status"], "requested_by": r["requested_by"], "requested_at": r["requested_at"]}
                for r in rows if r["status"] in ("pending", "denied")]
        return {"workspaces": ws, "pending_requests": pend}

    def _t_request_workspace_authorization(self, a, actor, agent):
        unknown = set(a) - {"path", "scope", "reason"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        return self.perms.request(a.get("path"), a.get("scope"), a.get("reason"), agent)

    def _t_get_observer_status(self, a, actor, agent):
        if a:
            raise invalid(sorted(a)[0], "unknown field")
        return self.observer_status()

    def _t_pause_observer(self, a, actor, agent):
        unknown = set(a) - {"minutes"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        minutes = a.get("minutes", 60)
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 1440:
            raise invalid("minutes", "integer 1-1440")
        from datetime import timedelta
        from .security import check_rate
        until = fmt(parse(self.store.clock.now()) + timedelta(minutes=minutes))
        with self.store.write() as c:
            check_rate(self.store, actor, c)
            current = self.store.get_setting("observer.paused_until")
            if current and current > until:
                until = current
            self.store.set_setting("observer.paused_until", until)
            self.store.audit(actor, "observer.pause", counts=True, until=until)
        return {"paused_until": until}

    def _t_export_user_model(self, a, actor, agent):
        unknown = set(a) - {"include_deleted", "include_projects"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        for k in ("include_deleted", "include_projects"):
            if k in a and not isinstance(a[k], bool):
                raise invalid(k, "boolean")
        return portability.export(self.store, actor=actor, include_deleted=a.get("include_deleted", False),
                                  include_projects=a.get("include_projects", True))

    def _t_import_user_model(self, a, actor, agent):
        unknown = set(a) - {"file_name", "dry_run"}
        if unknown:
            raise invalid(sorted(unknown)[0], "unknown field")
        name = a.get("file_name")
        if not isinstance(name, str) or not portability.FILE_RE.match(name):
            raise invalid("file_name", "a .jsonl file name in the imports folder")
        if a.get("dry_run", True) is not True:
            raise LalLiteError("PERMISSION_DENIED", "applying an import is a local step: lallite import jsonl "
                               f"<data dir>/imports/{name}")
        path = self.store.data_dir / "imports" / name
        if not path.is_file():
            raise LalLiteError("NOT_FOUND", "no such file in the imports folder")
        return portability.import_jsonl(self.store, path, dry_run=True, actor=actor)

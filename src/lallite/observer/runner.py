"""Optional, user-started workspace observer (architecture §9). Uses watchdog; never creates memories
or evidence, never calls an LLM, reads only inside granted workspaces."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from lallite.core.app import LalLite
from lallite.core.errors import LalLiteError
from lallite.core.security import ALWAYS_EXCLUDED_DIRS

QUIET_S = 2.0          # flush 2 s after the last event
MAX_WAIT_S = 10.0      # ... or 10 s after the first
OVERFLOW = 2000        # bigger batches are dropped and the workspace rescanned
POLL_S = 0.5
CONTROL_S = 2.0
HEARTBEAT_S = 10.0
POLLING_INTERVAL_S = 30


class _Lock:
    """Single-instance lock per data directory (OS file lock; stdlib only)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        self.fh = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fh.close()
            self.fh = None
            return False
        self.fh.seek(0)
        self.fh.truncate()
        self.fh.write(str(os.getpid()))
        self.fh.flush()
        return True

    def release(self) -> None:
        if self.fh:
            self.fh.close()
            self.fh = None


def lock_held(data_dir: Path) -> bool:
    lock = _Lock(data_dir / "observer.lock")
    if lock.acquire():
        lock.release()
        return False
    return True


class Batch:
    def __init__(self) -> None:
        self.paths: set[str] = set()
        self.moves: list[tuple[str, str]] = []
        self.first = 0.0
        self.last = 0.0

    def add(self, rel: str | None, move: tuple[str, str] | None = None) -> None:
        now = time.monotonic()
        if not self.paths and not self.moves:
            self.first = now
        self.last = now
        if move:
            self.moves.append(move)
        elif rel:
            self.paths.add(rel)

    def due(self) -> bool:
        if not self.paths and not self.moves:
            return False
        now = time.monotonic()
        return now - self.last >= QUIET_S or now - self.first >= MAX_WAIT_S

    def size(self) -> int:
        return len(self.paths) + len(self.moves)


class Observer:
    def __init__(self, data_dir: Path | None) -> None:
        self.app = LalLite(data_dir)
        self.s = self.app.store
        self.lock = _Lock(self.s.data_dir / "observer.lock")
        self.batches: dict[str, Batch] = {}
        self.mutex = threading.Lock()
        self.watches: dict[str, Any] = {}          # project_id -> (observer, mode)
        self.state = "starting"
        self.started_at = self.s.clock.now()

    # ------------------------------------------------------------ status
    def write_status(self) -> None:
        data = {"state": self.state, "pid": os.getpid(), "started_at": self.started_at,
                "heartbeat_epoch": time.time(), "queue_depth": sum(b.size() for b in self.batches.values()),
                "projects": {pid: mode for pid, (_, mode) in self.watches.items()}}
        path = self.s.data_dir / "observer.status.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)

    # ------------------------------------------------------------ watching
    def _handler(self, pid: str, root: str):
        from watchdog.events import FileSystemEventHandler

        observer = self

        class Handler(FileSystemEventHandler):
            def _rel(self, path: str) -> str | None:
                try:
                    rel = Path(os.path.relpath(path, root)).as_posix()
                except ValueError:
                    return None
                if rel.startswith("..") or any(p in ALWAYS_EXCLUDED_DIRS for p in rel.split("/")):
                    return None
                return rel

            def on_any_event(self, event) -> None:
                if event.is_directory and event.event_type != "moved":
                    return
                with observer.mutex:
                    batch = observer.batches.setdefault(pid, Batch())
                    if event.event_type == "moved":
                        src, dst = self._rel(event.src_path), self._rel(event.dest_path)
                        if event.is_directory:
                            if dst:
                                batch.add(None)                 # directory move: reconcile the project
                                observer._mark_rescan(pid)
                        elif src and dst:
                            batch.add(None, (src, dst))
                        elif dst:
                            batch.add(dst)
                        elif src:
                            batch.add(src)
                    else:
                        rel = self._rel(event.src_path)
                        if rel:
                            batch.add(rel)

        return Handler()

    def _watch(self, project) -> None:
        from watchdog.observers import Observer as NativeObserver
        from watchdog.observers.polling import PollingObserver
        handler = self._handler(project["id"], project["root_path"])
        mode = "native"
        try:
            obs = NativeObserver()
            obs.schedule(handler, project["root_path"], recursive=True)
            obs.start()
        except Exception:                                   # inotify limits, network drives, ...
            mode = "polling"
            obs = PollingObserver(timeout=POLLING_INTERVAL_S)
            obs.schedule(handler, project["root_path"], recursive=True)
            obs.start()
        self.watches[project["id"]] = (obs, mode)
        with self.s.write() as c:
            c.execute("INSERT OR IGNORE INTO observer_state(permission_id) VALUES (?)", (project["permission_id"],))
            c.execute("UPDATE observer_state SET watcher_mode=? WHERE permission_id=?",
                      (mode, project["permission_id"]))

    def _unwatch(self, pid: str) -> None:
        obs, _ = self.watches.pop(pid)
        obs.stop()
        obs.join(timeout=5)
        self.batches.pop(pid, None)

    def _mark_rescan(self, pid: str) -> None:
        self._rescan = getattr(self, "_rescan", set())
        self._rescan.add(pid)

    def sync_watches(self) -> None:
        """Watch exactly the currently permitted projects (revocation takes effect here, §9.1)."""
        permitted = {p["id"]: p for p in self.app.projects.permitted_projects()}
        for pid in list(self.watches):
            if pid not in permitted:
                self._unwatch(pid)
        for pid, proj in permitted.items():
            if pid not in self.watches and os.path.isdir(proj["root_path"]):
                self._watch(proj)

    # ------------------------------------------------------------ processing
    def reconcile(self, pids=None) -> None:
        self.state = "reconciling"
        self.write_status()
        for proj in self.app.projects.permitted_projects():
            if pids is None or proj["id"] in pids:
                try:
                    self.app.projects.scan(proj["id"])
                except LalLiteError as exc:
                    self._error(proj["permission_id"], exc.message)
        self.state = "running"

    def _error(self, permission_id: str, message: str) -> None:
        with self.s.write() as c:
            c.execute("UPDATE observer_state SET last_error=? WHERE permission_id=?", (message[:500], permission_id))

    def flush(self) -> None:
        due = []
        with self.mutex:
            for pid, batch in list(self.batches.items()):
                if batch.due():
                    due.append((pid, batch))
                    self.batches[pid] = Batch()
        for pid, batch in due:
            if batch.size() > OVERFLOW:
                self._mark_rescan(pid)
                continue
            try:
                self.app.projects.index_paths(pid, batch.paths, batch.moves)
                with self.s.write() as c:
                    perm = c.execute("SELECT permission_id FROM projects WHERE id=?", (pid,)).fetchone()
                    if perm:
                        c.execute("UPDATE observer_state SET last_event_at=? WHERE permission_id=?",
                                  (self.s.clock.now(), perm[0]))
            except LalLiteError:
                pass                       # permission changed between event and flush: dropped (§9.1)

    def paused(self) -> bool:
        until = self.s.get_setting("observer.paused_until")
        return bool(until and until > self.s.clock.now())

    # ------------------------------------------------------------ main loop
    def run(self, max_seconds: float | None = None) -> int:
        if not self.lock.acquire():
            print("The LalLite observer is already running for this data folder.", file=sys.stderr)
            return 1
        try:
            with self.s.write():
                self.s.set_setting("observer.control", None)
            if not self.app.projects.permitted_projects():
                print("No granted workspaces. Grant one with: lallite workspace grant <folder>", file=sys.stderr)
                return 1
            self.reconcile()
            self.sync_watches()
            self.write_status()
            started = last_control = last_beat = time.monotonic()
            was_paused = False
            while True:
                time.sleep(POLL_S)
                now = time.monotonic()
                if max_seconds is not None and now - started > max_seconds:
                    break
                if now - last_control >= CONTROL_S:
                    last_control = now
                    if self.s.get_setting("observer.control") == "stop":
                        break
                    self.sync_watches()
                    pending = getattr(self, "_rescan", set())
                    flagged = {r[0] for r in self.s.q(
                        "SELECT p.id FROM projects p JOIN observer_state o ON o.permission_id=p.permission_id "
                        "WHERE o.needs_rescan=1 AND p.status='active'")}
                    if (pending or flagged) and not self.paused():
                        self._rescan = set()
                        self.reconcile(pending | flagged)
                if self.paused():
                    if not was_paused:
                        self.state, was_paused = "paused", True
                        self.write_status()
                    with self.mutex:
                        for pid in self.batches:
                            self._mark_rescan(pid)          # reconcile what changed while paused
                        self.batches.clear()
                    continue
                if was_paused:
                    was_paused = False
                    self.state = "running"
                self.flush()
                if now - last_beat >= HEARTBEAT_S:
                    last_beat = now
                    self.write_status()
        except KeyboardInterrupt:
            pass
        finally:
            for pid in list(self.watches):
                self._unwatch(pid)
            self.state = "stopped"
            self.write_status()
            with self.s.write():
                self.s.set_setting("observer.control", None)
            self.lock.release()
            self.app.close()
        return 0


def start(data_dir: Path | None, detach: bool = False) -> Any:
    import importlib.util
    if importlib.util.find_spec("watchdog") is None:
        raise LalLiteError("OBSERVER_NOT_INSTALLED", "install the observer extra: pip install 'lallite[observer]'")
    if detach:
        cmd = [sys.executable, "-m", "lallite"] + (["--data-dir", str(data_dir)] if data_dir else []) + \
              ["observer", "run"]
        kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                                  "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kwargs)
        return {"started": True, "pid": proc.pid, "stop_with": "lallite observer stop"}
    print("LalLite observer running. Stop with Ctrl-C or `lallite observer stop`.", file=sys.stderr)
    code = Observer(data_dir).run()
    if code:
        raise SystemExit(code)
    return None

"""SQLite store: connections, pragmas, migrations, backups, settings, audit (architecture §5.3, §6.5, §6.8).

All writes go through :meth:`Store.write`, a ``BEGIN IMMEDIATE`` transaction, so read-check-write
sequences are atomic across every process sharing the database.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import time
from importlib import resources
from pathlib import Path
from typing import Any, Iterator

from .errors import LalLiteError
from .util import Clock, dumps, new_id

MIN_SQLITE = (3, 37, 0)
CONTENTLESS_DELETE_SQLITE = (3, 43, 0)
BACKUPS_KEPT = 3


def default_data_dir() -> Path:
    """Per-OS default, overridable with $LALLITE_HOME (architecture §5.2)."""
    env = os.environ.get("LALLITE_HOME")
    if env:
        return Path(env).expanduser()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "LalLite"
    if os.uname().sysname == "Darwin":
        return Path.home() / "Library" / "Application Support" / "LalLite"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "lallite"


def _migrations() -> list[tuple[int, str, str]]:
    found = []
    for entry in resources.files("lallite.core.migrations").iterdir():
        name = entry.name
        if name.endswith(".sql") and name[:4].isdigit():
            found.append((int(name[:4]), name, entry.read_text(encoding="utf-8")))
    return sorted(found)


class Store:
    """One connection to the LalLite database in ``data_dir``."""

    def __init__(self, data_dir: Path | str | None = None, clock: Clock | None = None,
                 busy_timeout_ms: int = 5000) -> None:
        if sqlite3.sqlite_version_info < MIN_SQLITE:
            raise LalLiteError("STORAGE_ERROR", f"SQLite {sqlite3.sqlite_version} is too old; 3.37+ required")
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            os.chmod(self.data_dir, 0o700)
        for sub in ("backups", "exports", "imports", "logs"):
            (self.data_dir / sub).mkdir(exist_ok=True)
        self.path = self.data_dir / "lallite.db"
        self.clock = clock or Clock()
        self.conn = sqlite3.connect(self.path, isolation_level=None, timeout=busy_timeout_ms / 1000,
                                    check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        for pragma in ("journal_mode = WAL", "foreign_keys = ON", f"busy_timeout = {busy_timeout_ms}",
                       "synchronous = NORMAL", "secure_delete = ON"):
            self.conn.execute(f"PRAGMA {pragma}")
        self.fts_available = self._detect_fts()
        self.contentless_delete = sqlite3.sqlite_version_info >= CONTENTLESS_DELETE_SQLITE
        self.migrate()

    # -- capabilities ---------------------------------------------------------------------
    def _detect_fts(self) -> bool:
        try:
            self.conn.execute("CREATE VIRTUAL TABLE temp._fts_probe USING fts5(x)")
            self.conn.execute("DROP TABLE temp._fts_probe")
            return True
        except sqlite3.OperationalError:
            return False

    @property
    def fts_mode(self) -> str:
        return "fts5" if self.fts_available else "none"

    @property
    def files_fts_mode(self) -> str:
        if not self.fts_available:
            return "none"
        return "direct_delete" if self.contentless_delete else "stale_filter"

    # -- transactions ---------------------------------------------------------------------
    @contextlib.contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE`` with a bounded retry on lock contention."""
        deadline = time.monotonic() + 10
        while True:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or time.monotonic() > deadline:
                    raise LalLiteError("STORAGE_BUSY", "database is busy; try again") from exc
                time.sleep(0.05)
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def q(self, sql: str, params: Any = ()) -> list[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: Any = ()) -> sqlite3.Row | None:
        return self.conn.execute(sql, params).fetchone()

    # -- migrations -----------------------------------------------------------------------
    def schema_version(self) -> int:
        row = self.one("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")
        if not row:
            return 0
        return self.one("SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations")["v"]

    def migrate(self) -> None:
        migrations = _migrations()
        latest = migrations[-1][0]
        current = self.schema_version()
        if current > latest:
            raise LalLiteError("SCHEMA_TOO_NEW", f"database schema v{current} is newer than this LalLite (v{latest})")
        if current:
            applied = {r["version"]: r["checksum"] for r in self.q("SELECT version, checksum FROM schema_migrations")}
            for version, _, sql in migrations:
                if version in applied and applied[version] != _sha(sql):
                    raise LalLiteError("SCHEMA_TAMPERED", f"migration {version} checksum mismatch")
        if current == latest:
            self._ensure_fts()
            return
        if current:
            self.backup(reason=f"v{current}")
        with self.write():
            if self.schema_version() < latest:     # another process may have migrated meanwhile
                for version, name, sql in migrations:
                    if version <= self.schema_version():
                        continue
                    for statement in _split_sql(sql):
                        self.conn.execute(statement)
                    if version == 1:
                        self._seed_user_entity()
                    self.conn.execute("INSERT INTO schema_migrations VALUES (?,?,?,?)",
                                      (version, name, _sha(sql), self.clock.now()))
        self._ensure_fts()

    def _seed_user_entity(self) -> None:
        now = self.clock.now()
        self.conn.execute(
            "INSERT INTO entities(id,type,name,origin,confidence,status,created_at,updated_at) "
            "VALUES ('ent_user','user','you','cli',1.0,'active',?,?)", (now, now))

    def _ensure_fts(self) -> None:
        if not self.fts_available:
            return
        with self.write():
            if not self.one("SELECT 1 FROM sqlite_master WHERE name='memories_fts'"):
                self.conn.execute("CREATE VIRTUAL TABLE memories_fts USING fts5("
                                  "content, key, content='memories', content_rowid='seq')")
            if not self.one("SELECT 1 FROM sqlite_master WHERE name='files_fts'"):
                extra = ", contentless_delete=1" if self.contentless_delete else ""
                self.conn.execute(f"CREATE VIRTUAL TABLE files_fts USING fts5(body, content=''{extra})")

    # -- backups --------------------------------------------------------------------------
    def backup(self, reason: str = "manual") -> Path:
        stamp = self.clock.now().replace(":", "").replace("-", "").replace(".", "")
        dest = self.data_dir / "backups" / f"lallite-{reason}-{stamp}.db"
        target = sqlite3.connect(dest)
        with target:
            self.conn.backup(target)
        target.close()
        backups = sorted((self.data_dir / "backups").glob("lallite-*.db"), key=lambda p: p.stat().st_mtime)
        for old in backups[:-BACKUPS_KEPT]:
            old.unlink()
        return dest

    def restore(self, source: Path) -> None:
        """Replace the live database from a backup (architecture §6.8)."""
        src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        try:
            if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise LalLiteError("STORAGE_ERROR", "backup failed its integrity check")
            if not src.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone():
                raise LalLiteError("INVALID_INPUT", "not a LalLite database", field="file", reason="not_lallite")
            src.backup(self.conn)
        finally:
            src.close()
        self.migrate()
        with self.write():
            self.conn.execute("DELETE FROM file_fts_map WHERE project_file_id NOT IN "
                              "(SELECT id FROM project_files WHERE status='present')")
            if self.fts_available:
                if self.contentless_delete:
                    self.conn.execute("DELETE FROM files_fts WHERE rowid NOT IN (SELECT fts_rowid FROM file_fts_map)")
                self.conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
            self.conn.execute("UPDATE observer_state SET needs_rescan = 1")

    # -- settings and audit ---------------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value_json FROM settings WHERE key=?", (key,))
        return json.loads(row["value_json"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.conn.execute("INSERT INTO settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET "
                          "value_json=excluded.value_json, updated_at=excluded.updated_at",
                          (key, dumps(value), self.clock.now()))

    def audit(self, actor: str, action: str, outcome: str = "ok", target_type: str | None = None,
              target_id: str | None = None, counts: bool = False, **details: Any) -> None:
        self.conn.execute(
            "INSERT INTO audit_log(id,at,actor,action,counts_toward_limit,target_type,target_id,outcome,details_json)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (new_id("aud"), self.clock.now(), actor, action, int(counts), target_type, target_id, outcome,
             dumps(details)))

    def integrity_ok(self) -> bool:
        return (self.one("PRAGMA integrity_check")[0] == "ok"
                and not self.q("PRAGMA foreign_key_check"))

    def close(self) -> None:
        self.conn.close()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_sql(sql: str) -> list[str]:
    """Split a migration file on statement boundaries (no semicolons inside our literals)."""
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    cleaned = "\n".join(ln.split("--")[0] if "'--" not in ln else ln for ln in lines)
    return [s.strip() for s in cleaned.split(";") if s.strip()]

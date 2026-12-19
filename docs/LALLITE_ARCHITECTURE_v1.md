# LalLite — Architecture Specification v1.3

| | |
|---|---|
| Status | **Draft for owner review. v1 approved in principle, not frozen.** No implementation has started; the repository has not been modified. |
| Version | 1.3 (2026-12-19). Second targeted correction pass (H1–H4); not a redesign. Change logs: Appendix C (v1.0 → v1.1), Appendix D (v1.1 → v1.2), Appendix E (v1.2 → v1.3). |
| Inputs | *LalLite — Foundation & Architecture Brief v1*; *Stage 1 Repository Audit* (approved 2026-12-19); owner decisions D1–D10; *Architecture v1 Review Feedback* (F1–F6); *Architecture v1.1 Final Review Corrections* (G1–G5, 2026-12-19); *v1.2 review corrections* (H1–H4, 2026-12-19) |
| Source repository | `41141D/ai-petApp`, `main` @ `9215b54` |
| Scope | Stage 1 deliverable (architecture specification). Stages 2–9 implement against this document. |

## 0. How to read this document

Every design statement carries one of three markers:

- **[D1]…[D10]**: an owner decision from 2026-12-19. Binding.
- **[BRIEF §n]**: a requirement taken directly from the brief. Binding.
- **[PROPOSED]**: a technical choice made by the architect to fill a gap. It is used as the default in this document but **is not approved**. Every [PROPOSED] item is listed in §17.

Items the architect could not decide without inventing product behaviour are **OPEN-n** (§18). Each states the interim behaviour that applies until resolved, always the most restrictive option.

Sections changed in v1.1 are marked **(v1.1)** with the review item that caused the change (F1–F6). Sections changed in v1.2 are marked **(v1.2)** with G1–G5:

| Item | Subject | Blocking |
|---|---|---|
| G1 | File-evidence authorization race | Yes |
| G2 | Memory-file snapshot watermarks | Yes, if OPEN-17 is adopted |
| G3 | Export rate limit specified | No |
| G4 | Graph and evidence lifecycle completeness | No |
| G5 | Memory-file integrity field | No |

Sections changed in v1.3 are marked **(v1.3)** with H1–H4:

| Item | Subject |
|---|---|
| H1 | Stale writer recovery; replacement `seq_floor` validated against the previous watermark (memory file, OPEN-17) |
| H2 | Lifecycle of merged entities, including eventual purge |
| H3 | Exact cascade for entities referenced by relationships asserted by memories with other subjects |
| H4 | `f.project_id = :project_id` in the Phase B authorization query |

### Owner decisions (binding)

| ID | Decision |
|---|---|
| D1 | Create branch `lallite-v2` from `main`. Preserve all Git history and the verified backup bundle. The new working tree contains no desktop-application code. |
| D2 | Use `watchdog` for the optional observer, kept separate from the core memory engine. |
| D3 | SQLite is the operational store; JSON/JSONL is the import/export format. |
| D4 | Ordinary deletion is soft-delete. Permanent purge requires explicit local confirmation. |
| D5 | Workspace authorization is CLI-only. Agents may request access; they cannot grant it. |
| D6 | Import legacy `LongTermMemory`. Preserve duplicates as superseded; activate the last-inserted value. Do not import conversations automatically. |
| D7 | Python 3.11+ for the companion and MCP server. |
| D8 | Two distribution paths: a standalone Agensi skill that is useful without the companion, and an optional local companion (storage, observation, MCP). The skill must not require a private server or companion. |
| D9 | Modular, lightweight, agent-agnostic. |
| D10 | No local LLM, vector database, GUI, cloud backend or mandatory background process. |

Neither review (F, G) approved any [PROPOSED] item or closed any OPEN item. v1 is approved "in principle" only. v1.2 preserves the product boundaries, Agensi independence, local-first approach, the host-agent / skill / companion separation, and the 16-tool MCP surface.

---

## 1. System overview

LalLite gives a host AI agent (Claude Code, Codex CLI, Cursor, OpenClaw, Gemini CLI, etc.) a persistent, inspectable model of its user and the user's projects. The host agent does all reasoning and conversation. LalLite stores, retrieves, links and audits context. [BRIEF objective]

```
                ┌─────────────────────────── host agent (any vendor) ───────────────────────────┐
                │  reasoning, conversation, its own web search / file tools                      │
                │                                                                                │
                │  loads ──► LalLite Skill (SKILL.md + references/)   ◄── distribution path A    │
                │              │ standalone mode: host capabilities only                         │
                │              │   (optional: portable memory file via host file tools, §14.5)   │
                │              │ companion mode: calls MCP tools                                 │
                └──────────────┼─────────────────────────────────────────────────────────────────┘
                               │ stdio (JSON-RPC), launched by host, dies with host
                ┌──────────────▼──────────────┐       distribution path B (optional, local)
                │  lallite mcp   (MCP server) │  ← only component that imports `mcp`
                └──────────────┬──────────────┘
                               │ in-process calls
                ┌──────────────▼──────────────────────────────────────────┐      ┌───────────────────────┐
                │  lallite.core  (stdlib only)                             │◄─────┤ lallite CLI           │
                │  memory · user_model · graph · projects · evidence ·     │      │ (user, local TTY)     │
                │  consolidation · security · storage · git · indexer      │      └───────────────────────┘
                └──────────────┬───────────────────────────────────────────┘
                               │ SQLite (WAL) — also the cross-process coordination point (§8.4)
                        lallite.db ◄──────────────────────────┐
                                                     ┌────────┴──────────────────┐
                                                     │ lallite observer          │ optional, user-started,
                                                     │ (watchdog)                │ never auto-started [D2, D10]
                                                     └───────────────────────────┘
```

---

## 2. Components, responsibilities and boundaries

### 2.1 Component table

| Component | Responsibility | Must not |
|---|---|---|
| **Skill** (`skill/lallite/`) | Tell the host agent when and how to retrieve, store, correct and cite user context; run research and project-understanding workflows; detect companion mode; enforce privacy rules at the conversational level; optionally run the portable memory-file workflow (§14.5, subject to OPEN-17). | Assume MCP, a shell, filesystem access or a companion [BRIEF §1, D8]. Contain personal data. Contain executable scripts ([PROPOSED], §14.4). |
| **`lallite.core`** | All domain logic: memory lifecycle, graph, projects, evidence, consolidation, permission checks, rate limiting, storage, migrations, import/export, git metadata, indexing. | Import `mcp`, `mcp_types`, `watchdog`, `pydantic` or any third-party package. Perform network I/O. Start threads that outlive the call. Cache database state across calls (v1.1, §6.8). |
| **`lallite.mcp_server`** | Translate MCP tool calls to core calls; schema validation; error mapping; identify the calling agent. | Contain domain logic. Grant permissions. Purge data. Touch the filesystem except through `core.security`. |
| **`lallite.cli`** | Local administrative surface: init, workspace grant/revoke, restore, reinstate, purge, import/export, legacy and memory-file import, observer control, backup restore, inspection. | Be invoked by agents as a substitute for MCP (the skill never instructs an agent to run grant/purge/restore commands). |
| **`lallite.observer`** | Watch authorized workspaces, batch events, reconcile, update file metadata/snapshots/index through core. | Create memories or evidence. Call an LLM [BRIEF §3]. Read outside authorized roots. Start without explicit user action [D10]. |

### 2.2 Dependency rule (enforced by test) — (v1.1, F6)

```
skill              → (nothing; text only)
lallite.core       → Python stdlib only; optional external binary `git`
lallite.mcp_server → lallite.core, mcp
lallite.cli        → lallite.core (+ lallite.observer, imported lazily, only for `observer` subcommands)
lallite.observer   → lallite.core, watchdog
```

`core` never imports from `mcp_server`, `cli` or `observer`. The `cli` never imports `mcp_server`, so administrative commands do not pay the MCP SDK's startup cost (§16.4). Tests T-ARCH-1 and T-ARCH-4 enforce this (§15.4).

### 2.3 Logical modules inside `core` [BRIEF §2]

| Module | Owns tables | Notes |
|---|---|---|
| `storage` | connection, pragmas, migrations, `schema_migrations`, `settings`, export/import, backup/restore | Only module that issues SQL DDL. |
| `memory` | `memories`, `memory_entities`, `memories_fts` | Create/read/edit/retract/soft-delete/restore/purge. |
| `user_model` | none (projection) | Builds the UOM from active memories (§7.5). Deterministic; no LLM. |
| `graph` | `entities`, `relationships` | Entity merge, relationship lifecycle. |
| `projects` | `projects` | Project registry and context assembly. |
| `indexer` | `project_files`, `file_snapshots`, `file_fts_map`, `files_fts` | Incremental; called by observer and by on-demand CLI scans. |
| `git` | none (reads repos) | Read-only `git` subprocess calls. |
| `evidence` | `evidence`, `evidence_links` | Provenance for every memory, entity and relationship; validation of file evidence (§11.1). |
| `consolidation` | `memory_conflicts` | Deterministic duplicate/contradiction detection (§11.3). |
| `security` | `permissions`, `audit_log` | Path canonicalisation, authorization checks, audit, shared rate limiting (§8.4). |

These are packages in one distribution, not services [BRIEF §2].

---

## 3. Distribution paths [D8]

### 3.1 Path A — standalone Agensi skill

- Artifact: a zip containing `lallite/SKILL.md` and `lallite/references/*.md`. Agensi distributes skills as zips containing a SKILL.md that users unzip into their agent's skills directory, and security-scans every listed skill. This is one reason the skill contains no scripts ([PROPOSED], §14.4).
- Requires nothing beyond a host agent that loads SKILL.md.
- Functionality and limitations: §14. Optional persistence via a user-controlled memory file: §14.5 (OPEN-17).

### 3.2 Path B — local companion

- Artifact: Python package `lallite` (PyPI name OPEN-1) installing the `lallite` command.
- Installs: `core` + `cli` + `mcp_server`. Observer is an extra: `lallite[observer]` adds `watchdog` [D2].
- Whether the MCP SDK should also become an extra (`lallite[mcp]`) so a CLI-only install carries no MCP dependencies is part of OPEN-21 (§16.5).
- The same skill zip is used in both paths; it switches to companion mode when the companion's MCP tools are present (§14.2) [PROPOSED].
- Host configuration: the user adds an MCP server entry whose command is `lallite mcp` (stdio). `references/companion-setup.md` documents this per host.

---

## 4. Repository layout and branch strategy

### 4.1 Branch and history [D1]

1. Tag the current `main` HEAD: `legacy-desktop-v1` → `9215b54`.
2. Create `lallite-v2` from `main` at `9215b54`. History is inherited unchanged.
3. First commit on `lallite-v2`: remove `aipetApp.py`, `renderer.py`, `dispatcher.py`, `promptbuilder.py`; replace `README.md`; add `.gitignore`, `docs/`. The commit message references the audit and the tag.
4. The backup bundle `ai-petApp-backup-2026-12-19.bundle` (verified: 11 commits, working tree identical to `main`) is **not committed**. Long-term storage location: OPEN-2. Interim: the owner keeps it locally.
5. `main` is not rewritten. Its future: OPEN-3.

No force-push and no history rewriting at any stage. These steps run in Stage 2, not now.

### 4.2 Layout on `lallite-v2`

```
.
├── README.md
├── LICENSE                         # OPEN-4
├── CHANGELOG.md
├── pyproject.toml                  # [PROPOSED] setuptools; extras: observer, dev (mcp extra: OPEN-21)
├── .gitignore                      # *.db, *.db-wal, *.db-shm, .venv/, dist/, __pycache__/, config*.py
├── docs/
│   ├── LALLITE_ARCHITECTURE_v1.md  # this document
│   ├── stage1-audit.md
│   ├── memory-file-format.md       # (v1.1) portable memory-file spec, only if OPEN-17 adopted
│   └── decisions/                  # one ADR per approved D/PROPOSED item
├── skill/
│   └── lallite/
│       ├── SKILL.md
│       └── references/
│           ├── memory-workflows.md
│           ├── memory-file.md      # (v1.1) only if OPEN-17 adopted
│           ├── project-context.md
│           ├── research-workflow.md
│           ├── privacy.md
│           ├── companion-setup.md
│           └── troubleshooting.md
├── src/
│   └── lallite/
│       ├── __init__.py · __main__.py
│       ├── core/
│       │   ├── errors.py · ids.py · clock.py · paths.py
│       │   ├── storage/   db.py · migrations/0001_initial.sql … · migrate.py · export.py
│       │   │              import_.py · legacy.py · memory_file.py (v1.1) · backup.py (v1.1)
│       │   ├── memory/ · user_model/ · graph/ · projects/ · indexer/
│       │   ├── git/ · evidence/ · consolidation/ · security/ (incl. ratelimit.py, v1.1)
│       ├── mcp_server/   server.py · schemas/ (v1.1, one JSON Schema per tool) · tools/ · errors.py
│       ├── cli/          main.py
│       └── observer/     runner.py · handlers.py · batching.py · control.py
├── tests/
│   ├── unit/ · integration/ · mcp/ · observer/ · security/ · fts/ (v1.1) · evidence/ (v1.1)
│   ├── concurrency/ (v1.1) · migration/ · legacy/ · memory_file/ (v1.1) · perf/ · skill/ (v1.1)
│   └── fixtures/legacy/ · fixtures/memory_file/    # synthetic only
└── tools/
    ├── package_skill.py
    └── measure_footprint.md        # (v1.1) measurement protocol (§16.3), no code
```

The legacy database file and any real memory file are never committed. Fixtures are synthetic.

---

## 5. Runtime model

### 5.1 Processes

| Process | Started by | Lifetime | Concurrency |
|---|---|---|---|
| `lallite mcp` | host agent (stdio) | until host closes stdin | **any number**: one per host session, several agents at once |
| `lallite <command>` | user | one command | may overlap with the others |
| `lallite observer run` | user only | until stopped | at most one per data directory (lock file) |

No process starts at login or install (OPEN-5) [D10]. Because several `lallite mcp` processes can run at once, **all limits and invariants that span requests are enforced inside SQLite transactions, never in process memory** (v1.1, F4; §8.4).

### 5.2 Data directory [PROPOSED]

| OS | Default |
|---|---|
| Windows | `%LOCALAPPDATA%\LalLite\` |
| macOS | `~/Library/Application Support/LalLite/` |
| Linux | `$XDG_DATA_HOME/lallite/` (fallback `~/.local/share/lallite/`) |

Override: `LALLITE_HOME` or `--data-dir` (needed on Windows machines whose system drive is full). Contents: `lallite.db` (+ `-wal`, `-shm`), `backups/`, `exports/`, `imports/`, `logs/`, `observer.lock`, `observer.status.json`. Directory mode `0700` on POSIX; Windows relies on per-user profile ACLs.

### 5.3 SQLite connection settings [PROPOSED]

```
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
PRAGMA synchronous = NORMAL;
PRAGMA secure_delete = ON;
```

Write transactions use `BEGIN IMMEDIATE` and stay short. Any read-check-write sequence that must be atomic across processes (rate limits, pending-request caps, version checks, consolidation) runs entirely inside one `BEGIN IMMEDIATE` transaction. File and git I/O are done before or after, never inside.

Minimum SQLite: 3.37 (STRICT, RETURNING). Feature detection at startup (v1.1, F3):

| Capability | Requirement | If missing |
|---|---|---|
| FTS5 | compiled in | `fts_mode = "none"`: LIKE fallback for memories; no file content search |
| Contentless delete | SQLite ≥ 3.43 (`contentless_delete=1`) | `files_fts` runs in `stale_filter` mode (§6.7) |

`lallite doctor` and `get_observer_status` report `sqlite_version`, `fts_mode` and `files_fts_mode`.

### 5.4 Agent identity

The MCP server records client name and version from the MCP `initialize` handshake as `agent_id` (e.g. `claude-code/2.1`). It is self-reported and unauthenticated. It is used for provenance, audit and **per-agent rate-limit buckets** (§8.4), never for authorization. Because it can be spoofed, every per-agent limit is backed by a global limit.

---

## 6. SQLite schema and migration strategy

### 6.1 Conventions [PROPOSED]

- **IDs:** `TEXT`, type prefix + 32 lowercase hex characters from `uuid.uuid4()` (`mem_`, `ent_`, `rel_`, `evd_`, `prj_`, `pfl_`, `snp_`, `perm_`, `cfl_`, `aud_`, `imp_`). Stable forever; survive export/import.
- **Integer row identity (v1.1, F3):** any table referenced by an FTS index has an explicit `INTEGER PRIMARY KEY`. SQLite's VACUUM may renumber implicit rowids of tables without an explicit `INTEGER PRIMARY KEY`, which would silently corrupt an FTS mapping. v1.0 mapped `memories_fts` to the implicit rowid; this is corrected.
- **User entity:** fixed ID `ent_user`, created by migration 0001.
- **Time:** UTC ISO-8601 with ms and `Z`, from `core.clock`.
- **Tables are `STRICT`.** JSON columns are `TEXT` checked with `json_valid()`.
- **Two clocks:** `created_at`/`updated_at` (recorded) vs `valid_from`/`valid_to` (true in the world).
- **Optimistic concurrency:** mutable rows carry `version INTEGER`.

### 6.2 Tables

The brief lists ten initial tables. This design keeps all ten and **adds eight**: `memory_entities`, `evidence_links`, `memory_conflicts`, `audit_log`, `import_batches`, `observer_state`, `file_fts_map` (v1.1), and FTS virtual tables. The additions are data-contract changes awaiting approval (OPEN-6).

```sql
-- 0001_initial.sql  (abridged; indexes in 6.3)

CREATE TABLE schema_migrations (
  version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL, applied_at TEXT NOT NULL
) STRICT;

CREATE TABLE settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL CHECK (json_valid(value_json)),
  updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE entities (
  id              TEXT PRIMARY KEY,
  type            TEXT NOT NULL CHECK (type IN
                    ('user','person','organization','project','place','technology','topic','document')),
  name            TEXT,                                -- NULL only when purged
  aliases_json    TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases_json)),
  attributes_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes_json)),
  origin          TEXT NOT NULL,
  confidence      REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  status          TEXT NOT NULL CHECK (status IN ('active','merged','deleted','purged')),
  merged_into_id  TEXT REFERENCES entities(id),
  status_before_delete TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, purged_at TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK ((status = 'purged') = (name IS NULL))
) STRICT;

CREATE TABLE memories (
  seq              INTEGER PRIMARY KEY,               -- (v1.1) stable FTS rowid
  id               TEXT NOT NULL UNIQUE,
  kind             TEXT NOT NULL CHECK (kind IN ('fact','preference','goal','constraint','event','note')),
  subject_id       TEXT NOT NULL DEFAULT 'ent_user' REFERENCES entities(id),
  project_id       TEXT REFERENCES projects(id),
  content          TEXT,
  key              TEXT,
  value_json       TEXT CHECK (value_json IS NULL OR json_valid(value_json)),
  content_hash     TEXT,
  origin           TEXT NOT NULL,
  confidence       REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  sensitivity      TEXT NOT NULL DEFAULT 'normal' CHECK (sensitivity IN ('normal','sensitive')),
  status           TEXT NOT NULL CHECK (status IN ('active','superseded','retracted','deleted','purged')),
  status_before_delete TEXT,
  supersedes_id    TEXT REFERENCES memories(id),
  superseded_by_id TEXT REFERENCES memories(id),
  valid_from TEXT, valid_to TEXT,
  agent_id         TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  retracted_at TEXT, retracted_by TEXT, retracted_reason TEXT,      -- (v1.1, F1)
  deleted_at TEXT, deleted_by TEXT, deleted_reason TEXT, purged_at TEXT,
  version          INTEGER NOT NULL DEFAULT 1,
  metadata_json    TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
  CHECK ((status = 'purged') = (content IS NULL))
) STRICT;

CREATE TABLE memory_entities (
  memory_id TEXT NOT NULL REFERENCES memories(id),
  entity_id TEXT NOT NULL REFERENCES entities(id),
  role      TEXT NOT NULL DEFAULT 'mentions' CHECK (role IN ('about','mentions')),
  PRIMARY KEY (memory_id, entity_id)
) STRICT;

CREATE TABLE relationships (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES entities(id),
  target_id TEXT NOT NULL REFERENCES entities(id),
  type TEXT NOT NULL CHECK (type IN ('works_on','member_of','knows','uses','located_in','part_of',
                                     'depends_on','owns','related_to')),           -- OPEN-7
  attributes_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(attributes_json)),
  origin TEXT NOT NULL, confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  status TEXT NOT NULL CHECK (status IN ('active','superseded','retracted','deleted','purged')),
  asserted_by_memory_id TEXT NOT NULL REFERENCES memories(id),     -- (v1.2, G4) lifecycle anchor, §6.9
  status_before_delete TEXT, supersedes_id TEXT REFERENCES relationships(id),
  valid_from TEXT, valid_to TEXT, agent_id TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, purged_at TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (source_id <> target_id)
) STRICT;

CREATE TABLE evidence (                                      -- (v1.1, F1/F2) structured, lifecycle-aware
  id                 TEXT PRIMARY KEY,
  source_type        TEXT NOT NULL CHECK (source_type IN
                       ('conversation','file','git_commit','web','import','legacy_import','memory_file','cli')),
  trust              TEXT NOT NULL CHECK (trust IN ('user','agent','external')),
  verification       TEXT NOT NULL CHECK (verification IN ('verified','unverified')),
  status             TEXT NOT NULL CHECK (status IN ('active','purged')),
  excerpt            TEXT CHECK (excerpt IS NULL OR length(excerpt) <= 500),
  -- file evidence
  project_id         TEXT REFERENCES projects(id),
  project_file_id    TEXT REFERENCES project_files(id) ON DELETE SET NULL,  -- identity survives renames
  rel_path_at_capture TEXT,
  file_hash_at_capture TEXT,
  -- web / commit / import evidence
  url                TEXT CHECK (url IS NULL OR length(url) <= 2048),
  commit_sha         TEXT,
  source_ref         TEXT,                     -- import batch id, legacy rowid ref, memory-file event id
  agent_id           TEXT,
  observed_at        TEXT NOT NULL,
  created_at         TEXT NOT NULL,
  purged_at          TEXT,
  CHECK (source_type <> 'file' OR (project_id IS NOT NULL AND rel_path_at_capture IS NOT NULL)
                                 OR status = 'purged'),
  CHECK (status <> 'purged' OR (excerpt IS NULL AND rel_path_at_capture IS NULL AND url IS NULL
                                AND source_ref IS NULL AND file_hash_at_capture IS NULL))
) STRICT;

CREATE TABLE evidence_links (
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  target_type TEXT NOT NULL CHECK (target_type IN ('memory','entity','relationship')),
  target_id   TEXT NOT NULL,
  linked_at   TEXT NOT NULL,
  PRIMARY KEY (evidence_id, target_type, target_id)
) STRICT;

CREATE TABLE memory_conflicts (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('contradiction','duplicate_candidate')),
  memory_a_id TEXT NOT NULL REFERENCES memories(id),
  memory_b_id TEXT NOT NULL REFERENCES memories(id),
  rule TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('open','resolved_a','resolved_b','resolved_both_valid','dismissed')),
  detected_at TEXT NOT NULL, resolved_at TEXT, resolved_by TEXT, resolution_note TEXT
) STRICT;

CREATE TABLE projects (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL UNIQUE REFERENCES entities(id),
  permission_id TEXT NOT NULL REFERENCES permissions(id),
  name TEXT, root_path TEXT,                             -- NULL only when purged
  vcs TEXT NOT NULL CHECK (vcs IN ('git','none')),
  status TEXT NOT NULL CHECK (status IN ('active','archived','deleted','purged')),
  last_scanned_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, purged_at TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
  version INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE project_files (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  rel_path TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('source','doc','manifest','config','data','other')),
  language TEXT, size_bytes INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
  content_hash TEXT,
  extract_json TEXT CHECK (extract_json IS NULL OR json_valid(extract_json)),
  status TEXT NOT NULL CHECK (status IN ('present','deleted')),
  first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
  UNIQUE (project_id, rel_path)
) STRICT;

CREATE TABLE file_snapshots (
  id TEXT PRIMARY KEY,
  project_file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
  change_type TEXT NOT NULL CHECK (change_type IN ('added','modified','deleted','renamed')),
  previous_rel_path TEXT,
  content_hash TEXT, size_bytes INTEGER, mtime_ns INTEGER, git_head TEXT,
  observed_at TEXT NOT NULL
) STRICT;

CREATE TABLE file_fts_map (                                  -- (v1.1, F3) ADDED
  fts_rowid       INTEGER PRIMARY KEY AUTOINCREMENT,         -- never reused, survives VACUUM
  project_file_id TEXT NOT NULL UNIQUE REFERENCES project_files(id) ON DELETE CASCADE,
  indexed_hash    TEXT NOT NULL,                             -- content_hash that was tokenised
  indexed_at      TEXT NOT NULL
) STRICT;

CREATE TABLE permissions (
  id TEXT PRIMARY KEY,
  root_path TEXT NOT NULL,
  scope TEXT NOT NULL CHECK (scope IN ('metadata','content')),
  status TEXT NOT NULL CHECK (status IN ('pending','granted','denied','revoked','expired')),
  exclusions_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(exclusions_json)),
  requested_by TEXT,
  request_reason TEXT CHECK (request_reason IS NULL OR length(request_reason) <= 500),
  requested_at TEXT NOT NULL,
  decided_at TEXT, decided_by TEXT CHECK (decided_by IS NULL OR decided_by IN ('cli','system')),
  expires_at TEXT,
  version INTEGER NOT NULL DEFAULT 1   -- (v1.2, G1) authorization generation: +1 on ANY change to
                                       -- status, scope, expires_at, exclusions_json or root_path
) STRICT;
-- (v1.1, F4) at most one pending request per (root, scope), enforced by the database:
CREATE UNIQUE INDEX permissions_one_pending ON permissions(root_path, scope) WHERE status = 'pending';

CREATE TABLE observer_state (
  permission_id TEXT PRIMARY KEY REFERENCES permissions(id),
  last_reconcile_at TEXT, last_event_at TEXT,
  needs_rescan INTEGER NOT NULL DEFAULT 0 CHECK (needs_rescan IN (0,1)),
  watcher_mode TEXT CHECK (watcher_mode IN ('native','polling')),
  last_error TEXT
) STRICT;

CREATE TABLE import_batches (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('jsonl','legacy_sqlite','memory_file')),
  source_sha256 TEXT NOT NULL, source_name TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL CHECK (status IN ('running','completed','failed','rolled_back')),
  report_json TEXT CHECK (report_json IS NULL OR json_valid(report_json))
) STRICT;

CREATE TABLE audit_log (                                      -- append-only; also the rate-limit ledger (8.4)
  id TEXT PRIMARY KEY,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,                  -- 'agent:<agent_id>' | 'cli' | 'observer' | 'system'
  action TEXT NOT NULL,
  counts_toward_limit INTEGER NOT NULL DEFAULT 0 CHECK (counts_toward_limit IN (0,1)),   -- (v1.1, F4)
  target_type TEXT, target_id TEXT,
  outcome TEXT NOT NULL CHECK (outcome IN ('ok','denied','error')),
  details_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(details_json))   -- never content
) STRICT;

-- FTS5 (skipped when unavailable)
CREATE VIRTUAL TABLE memories_fts USING fts5(content, key, content='memories', content_rowid='seq');
CREATE VIRTUAL TABLE files_fts USING fts5(body, content='', contentless_delete=1);  -- SQLite >= 3.43
-- on 3.37–3.42: USING fts5(body, content='')  and files_fts_mode = 'stale_filter' (6.7)
```

`memories_fts` (external content, keyed by `memories.seq`) is maintained by core code. It indexes `active`, `superseded` and `retracted` rows; rows are removed on soft-delete and purge, re-added on restore [PROPOSED].

### 6.3 Indexes [PROPOSED]

`memories(status, kind)`, `memories(subject_id, key, status)`, `memories(project_id, status)`, `memories(content_hash)`, `relationships(source_id, status)`, `relationships(target_id, status)`, `project_files(project_id, status)`, `project_files(project_id, content_hash)` (v1.1, rename detection), `file_snapshots(project_file_id, observed_at)`, `permissions(root_path, status)`, `evidence_links(target_type, target_id)`, `evidence_links(evidence_id)`, `evidence(project_file_id)`, `audit_log(at)`, `audit_log(actor, counts_toward_limit, outcome, at)` (v1.1, rate limiting), `audit_log(action, outcome, at)` (v1.2, G3, export limit), `relationships(asserted_by_memory_id)` (v1.2, G4).

`projects.version` (v1.2, G1) is likewise incremented on any change to `status`, `permission_id` or `root_path`; it is the project half of the authorization generation used in §11.1.

### 6.4 Origin vocabulary

| `origin` | Meaning | Who may set it |
|---|---|---|
| `user_stated` | The user said it directly to an agent or typed it in the CLI | agent (MCP), CLI |
| `agent_inferred` | The agent concluded it (including from files or web pages) | agent (MCP) |
| `observed` | Deterministic extraction from an authorized workspace | observer/indexer only (project tables only) |
| `imported` | Came from a LalLite JSONL export or a portable memory file; original origin kept in `metadata_json.original_origin` | importers only |
| `legacy_import` | Came from the old `LongTermMemory` table | legacy importer only |

### 6.5 Migration strategy

1. Numbered, forward-only SQL files `NNNN_name.sql`. Each runs in one transaction with its `schema_migrations` row.
2. On every startup (MCP, CLI, observer), `migrate.py`:
   - refuses with `SCHEMA_TOO_NEW` if the DB is newer than the code;
   - verifies the checksums of applied migrations (`SCHEMA_TAMPERED` on mismatch);
   - if migrations are pending: `BEGIN IMMEDIATE`, re-check the version, back up with the SQLite online backup API to `backups/lallite-v{old}-{timestamp}.db`, then apply.
3. Applied migration files are never edited.
4. No down-migrations; rollback = restore a backup (§6.8). Retention: last 3 migration backups [PROPOSED].
5. Every migration is tested from every earlier version (T-MIG-1).

### 6.6 `extract_json` contents (deterministic, no LLM) [PROPOSED]

| File kind | Extracted |
|---|---|
| Markdown / reStructuredText / txt | headings (≤ 50), first paragraph (≤ 500 chars) |
| `pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`, `requirements*.txt` | name, version, dependency names, scripts/entry points |
| Python source | module docstring first line, top-level classes/functions (`ast`) |
| Other source | language (by extension), line count |

### 6.7 File FTS identity (v1.1, F3)

**Mapping.** `files_fts` is contentless: it stores tokens, never text. Each indexed *version* of a file has exactly one `file_fts_map` row. `files_fts.rowid = file_fts_map.fts_rowid`, and `file_fts_map.project_file_id` points to the stable `project_files.id`. `fts_rowid` is `INTEGER PRIMARY KEY AUTOINCREMENT`, so it is never reused, even after deletes, and VACUUM cannot renumber it.

**Invariant I-FTS:** a `files_fts` row is *live* if and only if (a) a `file_fts_map` row has that `fts_rowid`, (b) the `project_files` row is `present`, (c) its project is `active`, and (d) the project's permission is `granted`, unexpired and `content` scope. Every query joins on (a)–(d), so a dangling or stale FTS row can never produce a result, whichever mode is in use.

**Two maintenance modes** (chosen at startup, §5.3):

| Mode | When | Removing an index entry |
|---|---|---|
| `direct_delete` | SQLite ≥ 3.43 | `DELETE FROM files_fts WHERE rowid = ?`, in the same transaction that deletes the map row |
| `stale_filter` | SQLite 3.37–3.42 | Delete only the map row; the orphaned FTS tokens are unreachable by I-FTS. When orphans exceed 25 % of rows or 50 MB of index [PROPOSED], `lallite index compact` (also run by the observer when idle) does `INSERT INTO files_fts(files_fts) VALUES('delete-all')` and re-indexes every live file from disk, after fresh permission checks. |

**Lifecycle events:**

| Event | `project_files` | `file_fts_map` / `files_fts` | Snapshot |
|---|---|---|---|
| Add (content scope, indexable) | insert, `present` | allocate new `fts_rowid`, insert tokens | `added` |
| Modify (hash changed) | update hash/size/mtime | remove old entry; allocate a **new** `fts_rowid` for the new content | `modified` |
| Modify (hash unchanged, mtime only) | update mtime | unchanged | none |
| Rename / move within one project (watchdog `moved` event, or reconcile finds one deleted and one added path with the same `content_hash` in the same batch) [PROPOSED] | **same row**, `rel_path` updated | **unchanged** (identity is `project_file_id`, not the path) | `renamed`, `previous_rel_path` set |
| Move across projects | treated as delete + add | old removed, new allocated | `deleted` + `added` |
| Delete | `status = 'deleted'` (row kept for history and evidence) | entry removed | `deleted` |
| File becomes non-indexable (size limit, binary, moved under an exclusion) | metadata updated | entry removed | `modified` |
| Permission downgraded to `metadata`, revoked or expired | unchanged (OPEN-11) | all entries for that permission removed in one transaction | none |
| Project purged | rows deleted (cascade) | map rows cascade-deleted; FTS entries removed (`direct_delete`) or orphaned then compacted (`stale_filter`) | cascade-deleted |
| Database restored from backup | as in backup | as in backup, consistent with it (§6.8) | as in backup |

**Query-time recheck** (every `search_project_files` content hit): join per I-FTS → run the full path check (§10.4) on `root_path/rel_path` → if the file's current hash differs from `indexed_hash`, return the hit **without a snippet** and with `stale: true`, and queue the file for re-indexing. Snippets are read from disk only after these checks.

### 6.8 Backup restore and caches (v1.1, F3)

`lallite backup restore <file>` (CLI only, confirmation required):

1. Validate that the file is a LalLite database (`schema_migrations` present, `PRAGMA integrity_check = ok`).
2. Copy it over the live database with the SQLite online backup API. This takes the write lock, so concurrent MCP servers and the observer see either the old or the new database, never a mix.
3. Run migrations if the backup is older (§6.5).
4. Post-restore repair, in one transaction:
   - delete `file_fts_map` rows whose `project_files` row is missing or `deleted`;
   - in `direct_delete` mode, delete `files_fts` rows with no map row (`DELETE FROM files_fts WHERE rowid NOT IN (SELECT fts_rowid FROM file_fts_map)`); in `stale_filter` mode, mark the index for compaction;
   - run `INSERT INTO memories_fts(memories_fts) VALUES('rebuild')` (external-content rebuild);
   - set `observer_state.needs_rescan = 1` for every workspace, because files on disk changed after the backup was taken.
5. If FTS5 is unavailable on the restoring machine, FTS tables are ignored and `fts_mode = "none"`.

AUTOINCREMENT state (`sqlite_sequence`) is restored with the backup, so `fts_rowid` values stay consistent within the restored database. Neither `file_fts_map` nor `files_fts` is ever exported; an import into another database rebuilds the file index from disk.

**No cross-call caching:** core holds no database state between calls (settings are re-read per call). After a restore, or after another process writes, the next call in any process sees the current database.

### 6.9 Graph record lifecycle (v1.2, G4)

v1.1 required evidence for every entity and relationship but gave agents no way to create either. v1.2 defines a **memory-anchored graph**: agents create graph records only *through* memory operations, and the CLI handles everything else. **No MCP tool is added; the 16-tool surface is unchanged.** The only interface changes are new optional fields on `create_memory` and `update_memory` (Appendix B).

#### 6.9.1 Who can create what

| Record | Created by | Mechanism | Evidence (I-EVD-1) |
|---|---|---|---|
| `ent_user` | migration 0001 | built-in sentinel | **Exempt** from I-EVD-1 (it is not a claim; it is the store's owner) |
| Entity (person, organization, place, technology, topic, document) | agent | `create_memory` / `update_memory` → `entities[]` item of form `{"new": {...}}` | linked to the **same evidence rows** as the memory (shared) |
| Entity (any type except `user`) | user | `lallite entity add --type --name [--alias]` | one `cli` evidence row |
| Project entity (`type = project`) | user | project registration: `lallite project add <path>`, or automatically when a workspace grant creates a project | one `cli` evidence row; agents cannot create `project` or `user` entities [PROPOSED] |
| Relationship | agent | `create_memory` / `update_memory` → `relationship` field; at most one per memory | shares the memory's evidence |
| Relationship | importer | JSONL import of records that carry `asserted_by_memory_id` and evidence | imported evidence |

There is deliberately **no standalone relationship**: every relationship has exactly one asserting memory (`asserted_by_memory_id NOT NULL`). The memory carries the human-readable statement ("The user works on the tide-sim project"); the relationship is its structured form.

#### 6.9.2 Entity matching on creation (agents)

An `entities[]` item `{"new": {"type", "name", "aliases?"}, "role"}` is resolved inside the write transaction:

1. Normalise name and aliases (NFKC, case-fold, collapse whitespace).
2. Look for `active` entities of the same `type` whose normalised name or any alias equals the normalised name.
3. Exactly one match → link to it (`entity_results[i].action = "matched"`). The existing entity is **not modified**; aliases offered by the agent that it lacks are returned as `warnings` for the user to add via CLI.
4. No match → create the entity with the memory's origin and confidence; link the memory's evidence rows to it (`"created"`).
5. Several matches → `INVALID_INPUT` with `details.candidates: [{id, name, aliases}]`; nothing written. The agent asks the user and retries with `{"id": …}`.

#### 6.9.3 Relationship lifecycle mirrors its asserting memory

| Memory event | Relationship effect (same transaction) |
|---|---|
| `create_memory` with `relationship` | relationship created, `status = active`, origin/confidence copied from the memory, evidence shared |
| Content-bearing edit (memory superseded) | old relationship → `superseded`. If `changes.relationship` is absent, a **copy** is created for the new memory (`supersedes_id` = old relationship); if it is an object, the new value is created instead; if it is `null`, no relationship is created for the new memory |
| Metadata-only edit with `changes.relationship` | not allowed: changing the relationship is content-bearing (§8.3.1) |
| Retract | → `retracted` |
| Soft-delete | → `deleted` (`status_before_delete` recorded) |
| Restore (CLI) | → `status_before_delete` |
| Purge | → `purged` tombstone: `attributes_json` cleared; `id`, `type`, `source_id`, `target_id` kept (identifiers, not content); evidence links removed per §12.5 |

A relationship never changes status independently of its memory. A request that would create a self-relationship (`source = target`) is `INVALID_INPUT`.

#### 6.9.4 Entity updates, merge, delete, restore and purge (CLI only)

Agents can create entities (via memories) but never update, merge, delete or purge them [PROPOSED].

| Operation | Command | Semantics |
|---|---|---|
| Rename / alias | `lallite entity rename <id> <name>`, `entity alias add|remove` | In place, `version+1`, audited. On rename the old name is appended to `aliases` so earlier references still match [PROPOSED]. |
| Merge | `lallite entity merge <from> <into>` | See 6.9.5. |
| Soft-delete | `lallite entity delete <id> [--cascade]` | (v1.3, H3) Without `--cascade`: refused while the entity's **reference set** (§6.9.4.1) is non-empty; the CLI lists it grouped by reason. With `--cascade`: the whole reference set is soft-deleted in one transaction, then the entity (§6.9.4.1) [PROPOSED]. `memory_entities` "mentions" links of other memories are hidden, not removed. `ent_user` and `merged` entities cannot be deleted (§6.9.5.1). |
| Restore | `lallite entity restore <id> [--with-cascade]` | Entity → `status_before_delete`. Memories deleted by its cascade are **not** restored unless `--with-cascade` is given, which restores exactly the memories recorded in that cascade batch that are still `deleted` (§6.9.4.1). |
| Purge | `lallite purge entity <id> [--cascade] [--include-merged]` | Only `deleted` or `merged` entities (merged: §6.9.5.1). Refused while the **purge reference set** (§6.9.4.1) contains any non-deleted record; with `--cascade`, deleted records in it are purged in the same transaction; without it, purge is refused while any non-purged record remains in the set. Refused while other entities have `merged_into_id` pointing at it unless `--include-merged` (§6.9.5.1). Then: its `memory_entities` rows deleted; `name`, `aliases_json`, `attributes_json` cleared; `status = purged`; its evidence links removed and evidence handled per §12.5. |

#### 6.9.4.1 Reference sets and cascade (v1.3, H3)

A relationship can reference entity X while its asserting memory has a different subject: "The user knows Sam" has `subject_id = ent_user` and asserts `ent_user → knows → Sam`. Because a relationship's status always equals its asserting memory's (§6.9.3), the only way to remove that relationship is to act on the memory. The cascade is therefore defined over **memories**, by exact reason.

**Reference set of X** (for delete): every memory M with `M.status ∈ {active, superseded, retracted}` such that

| Reason | Condition |
|---|---|
| R-SUBJ | `M.subject_id = X` |
| R-REL | M asserts a relationship R (`R.asserted_by_memory_id = M.id`) with `R.source_id = X` or `R.target_id = X`, and `R.status ≠ purged`, **whatever M's subject is** |

Memories that only *mention* X through `memory_entities` are **not** in the set: their content remains meaningful without the entity, and their mention link is hidden while X is deleted.

**`lallite entity delete X --cascade`**, one `BEGIN IMMEDIATE` transaction:

1. Compute the reference set inside the transaction.
2. Preview (before the transaction, re-verified inside it, which aborts if the set changed): counts per reason, and for R-REL the subjects of the affected memories (e.g. "3 memories about **you** assert relationships to Sam; 1 memory about **Alex** asserts a relationship to Sam"), so the user sees that memories about *other* subjects will be deleted. Confirmation phrase required.
3. Generate a cascade batch ID `cas_<32 hex>`.
4. Soft-delete every memory in the set (§12.1), with `deleted_by = 'cli:cascade:<cas_id>'` and `deleted_reason = 'entity delete <X>'`. Their relationships follow (§6.9.3). The other endpoint of each relationship (e.g. `ent_user`, Alex) is **not** affected.
5. Soft-delete X (`status_before_delete` recorded); record `metadata.cascade_batch = cas_id` in the audit row.
6. Memories already `deleted` before the cascade are untouched and not part of the batch.

**Restore with `--with-cascade`**: restores X, then every memory with `deleted_by = 'cli:cascade:<cas_id>'` that is still `deleted`, in one transaction. Consolidation (R2–R6) runs for each, and conflicts are reported. Memories the user restored or purged individually in the meantime are skipped and listed.

**Purge reference set of X** (for purge): every non-purged memory with reason R-SUBJ or R-REL as above (any status, including `deleted`), plus memories whose `project_id` points to a project whose entity is X.
- If any memory in this set is **not** `deleted` → purge refused (listing).
- If all are `deleted`: without `--cascade`, purge is refused (listing); with `--cascade`, they are purged in the same transaction as X (§12.3 step 3; their relationships with them), then X.

**Worked example.** X = Sam. M1 (subject Sam, "Sam lives in Lisbon"): R-SUBJ. M2 (subject `ent_user`, asserts user → knows → Sam): R-REL. M3 (subject Alex, asserts Alex → works_on → Sam's org; no Sam endpoint): not in the set. M4 (subject `ent_user`, mentions Sam): not in the set. `delete Sam --cascade` deletes M1, M2 and their relationships; M4 keeps its text, with its link to Sam hidden; M3 is unaffected.

#### 6.9.5 Entity merge and evidence

`lallite entity merge <from> <into>`, one `BEGIN IMMEDIATE` transaction, both entities `active` and of the same `type`:

1. **Pre-checks** (abort with a listing, nothing written): merging would create a self-relationship (a relationship between `from` and `into`); either entity is `ent_user`; both are `project` entities attached to different projects [PROPOSED].
2. `memories.subject_id`: `from` → `into` for memories of **every status except `purged`** (v1.3; v1.2 left the status range unstated).
3. `memory_entities`: repoint `from` → `into` (rows of purged memories were already removed at their purge); on primary-key collision keep one row with the stronger role (`about` > `mentions`).
4. `relationships.source_id` / `target_id`: `from` → `into` (all statuses except `purged`, so history stays consistent).
5. `projects.entity_id`: `from` → `into` if `from` is a project entity.
6. Aliases: `into.aliases ∪= {from.name} ∪ from.aliases`.
7. **Evidence:** every evidence row linked to `from` is **also** linked to `into` (new `evidence_links` rows; rows shared, not copied). `from` keeps its own links, so the merged tombstone retains its provenance and I-EVD-1 holds for both.
8. Existing chains: entities with `merged_into_id = from` are repointed to `into` (v1.3), so chains never exceed one hop.
9. `from.status = merged`, `merged_into_id = into`, `version+1`; `into.version+1`; audit row.

Unmerge is not supported; reversal means re-creating the entity [PROPOSED].

#### 6.9.5.1 Lifecycle of a merged entity (v1.3, H2)

After step 9, `from` is an inert record: no non-purged memory, relationship, `memory_entities` row or project references it. It keeps only its own name, aliases, evidence links and `merged_into_id`.

| Aspect | Behaviour |
|---|---|
| Status | `merged` is terminal except for purge. It counts as non-purged for I-EVD-1 (it keeps its evidence links). |
| Visibility | Excluded from `get_user_profile`, entity matching (§6.9.2) and search results. Shown by `lallite entity show <id>` with "merged into <into>". Exported (status `merged`, `merged_into_id`) so that IDs held elsewhere keep resolving after an import. |
| Reference by ID | An agent passing `{"id": from}` in `entities[]` or a relationship endpoint is **redirected** to `from.merged_into_id` (always one hop, step 8), with warning `redirected_from_merged`. If that target is not `active` → `INVALID_STATE`, nothing written. |
| Rename, alias, merge, delete, restore | Refused (`INVALID_STATE`). The merge already moved everything; operate on `into`. |
| Effect of `into` being soft-deleted | `from` is unchanged. Redirects then fail with `INVALID_STATE` until `into` is restored. |
| Purge `from` directly | `lallite purge entity <from>`, allowed without a prior delete. In one transaction: delete `from`'s evidence links (evidence shared with `into` through merge step 7 still has live links to `into`, so it is kept, I-EVD-3; evidence linked only to `from` becomes orphaned and is auto-purged, §12.5); clear `name`, `aliases_json`, `attributes_json`; set `merged_into_id = NULL`; `status = purged`. The preview warns that **`from`'s name and aliases remain as aliases of `into`** (copied at merge step 6). `--strip-aliases` also removes exactly those strings from `into.aliases` (version+1, audited) [PROPOSED]. |
| Purge `into` while merged entities point to it | Refused, listing them, unless `--include-merged`, which purges every entity with `merged_into_id = into` first (as in the row above) and then `into`, all in one transaction. Since chains are one hop, this set is complete. |
| `purge all` | Covered by §12.3.1 step 8 (`merged_into_id` cleared, all non-user entities deleted). |
| Export / import | A merged entity is imported as `merged`. If its `merged_into_id` target is absent from the import, the merged record is imported with `merged_into_id = NULL` and reported; it stays inert. |

#### 6.9.6 How I-EVD-1 holds

Every path that creates a non-purged entity, relationship or memory links evidence in the same transaction (table 6.9.1, §11.1, §13, §14.5.7). Every path that removes links (purge of a target, `purge evidence`) either purges the target itself or leaves a link to the evidence tombstone (§12.5). Merge only adds links. Soft-delete, restore, retract and supersede never touch links. Test T-EVD-9 enumerates every creation path and checks the invariant after each.

---

## 7. Canonical data contracts

JSON shapes used by MCP outputs, JSONL export/import and tests. Field names and enums match the schema. **This is the data contract**; changes after approval require a recorded decision [BRIEF §10]. Machine-readable input schemas for every MCP tool are in Appendix B; they are normative.

### 7.1 Memory

```json
{
  "id": "mem_3f2a…",
  "record_type": "memory",
  "kind": "preference",
  "subject_id": "ent_user",
  "project_id": null,
  "content": "Prefers tea over coffee.",
  "key": "diet.caffeine",
  "value": "tea",
  "origin": "user_stated",
  "confidence": 1.0,
  "sensitivity": "normal",
  "status": "active",
  "supersedes_id": "mem_91c0…",
  "superseded_by_id": null,
  "valid_from": "2026-12-01T00:00:00.000Z",
  "valid_to": null,
  "retraction": null,
  "entities": [{"id": "ent_user", "role": "about"}],
  "relationship_id": null,
  "evidence": [ Evidence, … ],
  "evidence_count": 1,
  "provenance_state": "intact",
  "open_conflicts": [],
  "agent_id": "claude-code/2.1",
  "created_at": "…", "updated_at": "…", "version": 1,
  "metadata": {}
}
```

- `retraction` (v1.1, F1): `null` or `{"at", "by", "reason"}` when `status = "retracted"`.
- `provenance_state` (v1.1, F2): `"intact"` if at least one linked evidence row is `active`; `"partially_purged"` if some are purged; `"purged"` if all linked evidence is purged.

Limits [PROPOSED]: `content` 1–2,000 chars; `key` ≤ 120 chars matching `^[a-z0-9]+(\.[a-z0-9_-]+)*$`; `value` serialised ≤ 2,000 bytes; ≤ 20 entity links; ≤ 5 evidence items per call; `excerpt` ≤ 500 chars.

### 7.2 Entity

```json
{"id": "ent_…", "record_type": "entity", "type": "person", "name": "Example Person",
 "aliases": [], "attributes": {}, "origin": "user_stated", "confidence": 1.0,
 "status": "active", "merged_into_id": null, "created_at": "…", "updated_at": "…", "version": 1}
```

### 7.3 Relationship

```json
{"id": "rel_…", "record_type": "relationship", "source_id": "ent_user", "target_id": "ent_…",
 "type": "works_on", "attributes": {}, "origin": "user_stated", "confidence": 1.0,
 "status": "active", "asserted_by_memory_id": "mem_…", "supersedes_id": null,
 "valid_from": null, "valid_to": null,
 "created_at": "…", "updated_at": "…", "version": 1}
```

(v1.2, G4) `asserted_by_memory_id` is required. A relationship's `status`, `origin` and `confidence` always equal those of its asserting memory (§6.9.3). The Memory contract (§7.1) gains `"relationship_id": "rel_…" | null`.

### 7.4 Evidence (v1.1, F1/F2)

```json
{"id": "evd_…", "record_type": "evidence",
 "source_type": "file", "trust": "external", "verification": "verified", "status": "active",
 "excerpt": "Requires Python 3.11+",
 "file": {"project_id": "prj_…", "project_file_id": "pfl_…",
          "rel_path_at_capture": "README.md", "file_hash_at_capture": "sha256:…",
          "current_rel_path": "docs/README.md", "current_state": "present"},
 "url": null, "commit_sha": null, "source_ref": null,
 "agent_id": "claude-code/2.1", "observed_at": "…",
 "shared_with": 2,
 "links": [{"target_type": "memory", "target_id": "mem_…"}]}
```

- `file.current_rel_path` / `current_state` (`present` | `deleted` | `unknown`) are resolved through `project_file_id`, so renames are followed without rewriting the evidence. In MCP output they are included only if the project's permission is currently granted; otherwise `file` contains only `project_id` and `current_state: "unknown"`.
- A purged evidence row appears as `{"id", "record_type": "evidence", "status": "purged", "source_type", "observed_at", "purged_at"}`, with nothing else.
- `shared_with` = number of other targets linked to the same evidence row.

| `source_type` | `trust` | `verification` |
|---|---|---|
| `conversation` (memory origin `user_stated`) | `user` | `unverified` (the agent's report of what the user said) |
| `conversation` (memory origin `agent_inferred`) | `agent` | `unverified` |
| `file` | `external` | `verified` (path authorized, hash computed, excerpt found in file; §11.1) |
| `web` | `external` | `unverified` (LalLite never fetches URLs) |
| `git_commit` | `external` | `verified` when the commit exists in an authorized repo |
| `import`, `memory_file` | as recorded in the source, capped at `agent` unless the source was a LalLite export | `unverified` |
| `legacy_import` | `user` | `unverified` |
| `cli` | `user` | `verified` |

### 7.5 User-Oriented Model (UOM) projection — `get_user_profile`

Computed on request from active memories and relationships; not stored; no generated prose [PROPOSED].

```json
{
  "generated_at": "…", "schema_version": 1,
  "identity": [ … ], "preferences": [ … ], "goals": [ … ], "constraints": [ … ],
  "people": [ … ], "projects": [ … ],
  "open_conflicts": 2,
  "counts": {"active_memories": 143, "inferred": 37}
}
```

Each memory summary is `{id, content, origin, confidence, provenance_state, updated_at}`. Ordering: `user_stated` first, then confidence descending, then most recently updated. Default 20 per section. `sensitive` memories are omitted unless requested explicitly (policy: OPEN-8).

### 7.6 JSONL export file

- Line 1: `{"record_type":"manifest","format":"lallite-export","format_version":1,"schema_version":N,"exported_at":"…","lallite_version":"…","includes_deleted":false,"counts":{…}}`.
- Then one record per line: entities → memories → relationships → evidence (v1.2: memories now precede relationships because relationships reference their asserting memory). Projects: metadata only. A relationship is exported only if its asserting memory is exported. Imports run in one transaction with `PRAGMA defer_foreign_keys = ON`.
- (v1.1, F2) Evidence is exported if linked to at least one exported target. Purged evidence linked to an exported target is exported as its tombstone, so links stay valid after import. `file.project_file_id` and `current_*` are omitted (machine-local); `rel_path_at_capture`, `file_hash_at_capture` and `excerpt` are kept.
- UTF-8, `\n`, keys sorted (diffable, hashable).
- **Never exported:** `permissions`, `audit_log`, `observer_state`, `settings`, `file_fts_map`, FTS tables, purged content (OPEN-9).

### 7.7 Portable memory file (v1.1, F5)

Format `lallite-memory-file`, format_version 1. Defined in §14.5.3. It is a separate contract from the export format: it is written by agents through generic file tools, so it is append-only and tolerant of malformed lines.

---

## 8. MCP interface

### 8.1 General behaviour

- SDK: official `mcp` Python SDK 2.x (`from mcp.server.mcpserver import MCPServer`), stdio transport only. No HTTP transport is started [PROPOSED]. Dependency decision pending (OPEN-21, §16).
- The 16 tools from the brief [BRIEF §5], no others (restore, reinstate, purge, conflict listing are CLI-only; OPEN-10).
- **(v1.1, F1) Schema authority:** each tool's input schema lives in `mcp_server/schemas/<tool>.json` and is the single source of truth. The MCP tool declaration is generated from it, core validators are tested against it (T-CON-1), and the documentation tables in §8.3 are checked against it (T-CON-2). Appendix B reproduces the v1.1 schemas. All objects use `additionalProperties: false`. Unions use `oneOf` with a `const` discriminator.
- Success: `{"ok": true, "data": …, "warnings": [...]}`. Failure: MCP tool error (`isError: true`) with `{"ok": false, "error": {"code", "message", "retryable", "details"}}`. No file contents, out-of-root absolute paths or stack traces in messages.
- File- and web-derived text is returned only inside `external_content` objects with `"trust": "external"`.
- Every call writes an `audit_log` row **in the same transaction as its effect** (or in its own transaction for reads and denials).
- Paginated tools: opaque `cursor`; `limit` default 10, max 50 unless stated.

### 8.2 Error codes

| Code | Meaning | Retryable |
|---|---|---|
| `INVALID_INPUT` | Schema or semantic validation failed; `details.field`, `details.reason` | no |
| `NOT_FOUND` | ID does not exist, or is purged | no |
| `INVALID_STATE` | (v1.1) Operation not allowed in the target's current status (e.g. retracting a superseded memory); `details.status` | no |
| `VERSION_CONFLICT` | `expected_version` ≠ current; `details.current_version` | yes (after re-read) |
| `PERMISSION_DENIED` | Operation not allowed for agents | no |
| `WORKSPACE_NOT_AUTHORIZED` | Path/project outside a granted workspace, or scope too low; `details.required_scope` | no |
| `AUTHORIZATION_CHANGED` | (v1.2, G1) Workspace or project authorization changed between file-evidence validation and commit; nothing was written. `details.reason` ∈ {`permission_changed`, `permission_not_granted`, `scope_insufficient`, `expired`, `project_changed`, `project_inactive`, `file_removed`, `binding_mismatch` (v1.3)} | yes (re-validation will return the definitive answer) |
| `AUTHORIZATION_PENDING` | A request exists and awaits the user's CLI decision | no |
| `EVIDENCE_MISMATCH` | (v1.1) File-evidence excerpt not found in the current file | no |
| `EVIDENCE_STALE` | (v1.1) Supplied `content_hash` ≠ current file hash | yes (after re-reading the file) |
| `RATE_LIMITED` | Shared limit reached (§8.4); `details.scope`, `details.retry_after_s` | yes |
| `OBSERVER_NOT_RUNNING` / `OBSERVER_NOT_INSTALLED` | observer-dependent operation | no |
| `STORAGE_BUSY` | Lock not acquired within busy_timeout + retries | yes |
| `STORAGE_ERROR` | Integrity or I/O failure | no |
| `SCHEMA_TOO_NEW` / `SCHEMA_TAMPERED` | §6.5 | no |
| `LIMIT_EXCEEDED` | Input or result exceeds a hard limit | no |
| `INTERNAL` | Unexpected; `details.ref` correlation id | no |

### 8.3 Tool specifications (v1.1, F1)

Exact input schemas: Appendix B. "Summary" = `{id, content, kind, origin, confidence, status, provenance_state, updated_at}`. "Mutating" tools count toward the shared write limit (§8.4).

| # | Tool | Input (summary) | Output `data` | Behaviour and specific errors |
|---|---|---|---|---|
| 1 | `get_user_profile` | `sections?`, `max_items_per_section?` (1–50) | UOM (§7.5) | Read-only. |
| 2 | `search_memories` | `query?` (≤ 500), `kinds?`, `origins?`, `statuses?` ⊆ {active, superseded, retracted} (default [active]), `project_id?`, `entity_id?`, `key_prefix?`, `limit?`, `cursor?` | `{items: Memory[] (evidence ≤ 3 per item), next_cursor}` | FTS5 bm25, then origin, confidence, recency. `deleted` cannot be requested (not in the schema enum) [PROPOSED]. |
| 3 | `create_memory` *(mutating)* | `content`, `kind`, `origin` ∈ {user_stated, agent_inferred}, `confidence?`, `key?`, `value?`, `subject_id?`, `project_id?`, `entities?`, `valid_from?`, `valid_to?`, `supersedes_id?`, `sensitivity?`, `evidence?: EvidenceInput[1..5]`, (v1.2) `entities[]` items may be `{new: {type, name, aliases?}, role}`, (v1.2) `relationship?: {type, source, target, attributes?}` | `{memory, consolidation: {action, duplicate_of?, conflicts[]}, evidence_results: [{index, evidence_id, verification}], entity_results: [{index, entity_id, action: "matched"\|"created"}], relationship_id}` | `confidence` required when `origin = agent_inferred` (schema `if/then`). Evidence rules: §11.1, including the in-transaction authorization recheck (§11.1.1, v1.2). Graph records: §6.9. If `origin = user_stated` and no `conversation` item is supplied, one is added automatically (no excerpt). Consolidation: §11.3. Whole call is atomic: if any evidence item fails validation, nothing is written. |
| 4 | `update_memory` *(mutating)* | **`operation: "edit"`**: `id`, `expected_version`, `changes` (≥ 1 of: `content`, `key`, `value`, `kind`, `subject_id`, `project_id`, `confidence`, `valid_from`, `valid_to`, `sensitivity`, `entities`, (v1.2) `relationship` (object or null; content-bearing)), `origin?`, `reason`, `evidence?`. **`operation: "retract"`**: `id`, `expected_version`, `reason`, `evidence?` | edit: `{previous: Memory, current: Memory, mode: "superseded" \| "in_place"}`; retract: `{memory: Memory, resolved_conflicts: [cfl_id]}` | See §8.3.1. |
| 5 | `delete_memory` *(mutating)* | `id`, `expected_version?`, `reason?` | `{id, status: "deleted", restorable: true, restore_hint}` | Soft-delete [D4], §12.1. Allowed from `active`, `superseded`, `retracted`. `INVALID_STATE` if already deleted. |
| 6 | `list_projects` | `status?`, `limit?`, `cursor?` | `{items: [{id, name, vcs, root_name, permission_scope, last_activity_at, file_count}], next_cursor}` | `root_name` = folder name only [PROPOSED]. |
| 7 | `get_project_context` | `project_id`, `detail?` ∈ {summary, standard, full}, `max_files?` (1–200) | layered context (as v1.0) | Lazy loading [BRIEF §7]. |
| 8 | `get_project_history` | `project_id`, `since?`, `until?`, `kinds?` ⊆ {commit, file_change, memory}, `limit?`, `cursor?` | `{events: [{at, kind, ref, summary}], next_cursor}` | Commits read on demand via `git log`. |
| 9 | `search_project_files` | `query` (1–200), `project_id?`, `path_glob?`, `mode?` ∈ {path, content} (default path), `limit?` | `{items: [{project_id, project_file_id, rel_path, kind, language, score, stale?, external_content?: {snippet, trust}}]}` | (v1.1) `mode` made explicit. `path` needs `metadata` scope; `content` needs `content` scope and FTS5. Without a `project_id`, only permitted projects are searched and `warnings` lists those skipped. Recheck per §6.7. |
| 10 | `get_recent_project_changes` | `project_id?`, `since?` (default 24 h), `limit?` | `{changes: [{project_id, project_file_id, rel_path, change_type, previous_rel_path?, observed_at, git_head}], observer_running}` | Works without an observer. |
| 11 | `list_authorized_workspaces` | none | `{workspaces: [{permission_id, root_name, scope, status, expires_at}], pending_requests: [{request_id, root_name, scope, requested_by, requested_at, expires_at}]}` | |
| 12 | `request_workspace_authorization` *(mutating)* | `path` (≤ 4096), `scope`, `reason` (1–500) | `{request_id, status, cli_command?, existing: bool}` | Concurrency and caps: §8.5. `status` may be `pending`, `granted` (already covered), or `denied` (recently denied; §8.5). |
| 13 | `get_observer_status` | none | `{installed, running, paused_until, pid, started_at, workspaces[], queue_depth, sqlite_version, fts_mode, files_fts_mode}` | `running` false if heartbeat > 30 s old. |
| 14 | `pause_observer` *(mutating)* | `minutes?` (1–1440, default 60) | `{paused_until}` | No resume tool [PROPOSED]. Repeated pauses extend to the later of the two times. |
| 15 | `export_user_model` *(mutating)* | `include_deleted?` (default false), `include_projects?` (default true) | `{file_name, path_hint, counts, sha256}` | Writes only into `exports/` [PROPOSED]. Subject to the global export limit (§8.4.1, v1.2) as well as the general write limit. |
| 16 | `import_user_model` | `file_name` (pattern `^[A-Za-z0-9._-]{1,128}\.jsonl$`, resolved inside `imports/`), `dry_run` (**`const: true`** while OPEN-10 is unresolved) | `{plan: {new, identical_skipped, id_conflicts, would_supersede, invalid_lines}}` | (v1.1) v1.0 advertised an `apply_token` that no input accepted and an apply path that was always denied. The schema now accepts only dry runs; applying is `lallite import jsonl` on the CLI. If OPEN-10 later allows agent-applied imports, the schema changes with a recorded decision. |

#### 8.3.1 `update_memory` behaviour (v1.1, F1)

**Edit, content-bearing.** If `changes` contains any of `content`, `key`, `value`, `kind`, `subject_id`, `project_id` or (v1.2) `relationship`, the edit supersedes:

1. Preconditions: target `status = active`, `version = expected_version`; else `INVALID_STATE` / `VERSION_CONFLICT`.
2. `origin` is **required** for content-bearing edits (`user_stated` when the user asked for the correction, `agent_inferred` otherwise). Confidence rules as for create (§11.2).
3. A new memory is created with all unchanged fields copied, the changes applied, and `supersedes_id = target`. The target becomes `superseded`, `superseded_by_id` set, `valid_to` set to the new memory's `valid_from` or now.
4. Evidence: the new memory is linked to **all of the target's evidence** (shared rows, §12.5) plus any new `evidence` items. Sharing preserves provenance across versions.
5. `subject_id` changes must reference an `active` entity. `project_id` changes must reference an `active` project; setting it to `null` moves the memory to global scope.
6. Consolidation (§11.3) runs on the new memory.
7. (v1.2) The asserting memory's relationship follows §6.9.3. If any `evidence` item is of type `file`, the in-transaction authorization recheck (§11.1.1) applies to the whole edit.

**Edit, metadata-only.** `confidence`, `valid_from`, `valid_to`, `sensitivity`, `entities` alone: applied in place, `version+1`, audited. `origin` must be absent. Confidence is still bounded by the memory's origin (§11.2).

**Retract.** For a memory that was wrong rather than changed:

1. Preconditions: `status = active`; `INVALID_STATE` for superseded, retracted, deleted or purged; `VERSION_CONFLICT` on version mismatch.
2. `status = retracted`, `retracted_at/by/reason` set, `version+1`. `valid_to` is **not** set: a retraction says the statement was never true, not that it stopped being true.
3. The memory stays in `memories_fts` but is excluded from default search and the profile. It can be requested with `statuses: ["retracted"]`.
4. Every `open` conflict involving the memory is resolved in favour of the other side (`resolved_a`/`resolved_b`, `resolved_by = agent:<id>`, note "retracted").
5. Optional `evidence` items (e.g. the user saying "that's wrong") are linked to the retracted memory.
6. Reversal: CLI `lallite memory reinstate <id>` [PROPOSED]; no MCP path.

Differences from `delete_memory`: a retracted memory remains visible on request as a record of an error; a deleted one is hidden from agents entirely and is a candidate for purge.

### 8.4 Shared rate limiting (v1.1, F4)

v1.0 limits were per MCP process, so N simultaneous servers multiplied the limit by N. v1.1 enforces limits in the database.

**Ledger.** `audit_log` rows with `counts_toward_limit = 1` and `outcome = 'ok'` are the ledger. Mutating MCP tools (§8.3) set the flag. CLI and observer actions never count.

**Algorithm** (inside the same `BEGIN IMMEDIATE` transaction as the write):

```
now   = clock.now()
agent = count(*) WHERE actor = 'agent:'||agent_id AND counts_toward_limit=1 AND outcome='ok' AND at > now-60s
total = count(*) WHERE actor LIKE 'agent:%'       AND counts_toward_limit=1 AND outcome='ok' AND at > now-60s
if agent >= PER_AGENT or total >= GLOBAL:
    insert audit row outcome='denied'; COMMIT; return RATE_LIMITED(retry_after_s = seconds until oldest counted row leaves the window)
perform write; insert audit row outcome='ok', counts_toward_limit=1; COMMIT
```

Because SQLite allows one writer at a time across all processes, check-then-write is atomic: two servers cannot both see "29" and both write the 30th. The window is a sliding 60 s using UTC wall time from one machine.

| Limit [PROPOSED] | Value |
|---|---|
| Per `agent_id`, mutating calls | 30 / 60 s |
| All agents combined | 60 / 60 s |
| `export_user_model` (additionally) | 5 / 3,600 s, all agents combined (§8.4.1) |

Agent IDs are self-reported, so an agent could present several names. The global limit bounds that case. Denied attempts are themselves audited and do not count.

Cost: one indexed range count per write (`audit_log(actor, counts_toward_limit, outcome, at)`). Audit rows older than 24 h are irrelevant to limits; audit retention is unchanged (no automatic pruning; part of OPEN-15's retention question).

#### 8.4.1 Export limit and exact window semantics (v1.2, G3)

**Action identity.** Every `export_user_model` call by an agent writes audit rows with these `action` values:

| `action` | When | `outcome` | `counts_toward_limit` |
|---|---|---|---|
| `export.user_model.reserve` | slot granted, before the file is written | `ok` | 1 |
| `export.user_model.complete` | file written and renamed into place | `ok` | 0 |
| `export.user_model.failed` | file write failed after reservation | `error` | 0 |
| `export.user_model.reserve` | slot refused | `denied` | 0 |

CLI exports (`lallite export`) use `actor = 'cli'` and are never counted.

**Timestamps.** `at` is produced by `core.clock` as fixed-width UTC `YYYY-MM-DDTHH:MM:SS.sssZ`, so lexicographic order equals time order and range comparisons can be done on the text column. Cutoffs are computed in Python from the same clock and formatted identically.

**Sliding window.** A counted row at time *t* occupies a slot during the half-open interval (*t*, *t* + *W*]. A request at time *now* counts rows with `at > now − W`. Window lengths: general writes *W* = 60 s; exports *W* = 3,600 s.

**Transaction 1: reserve** (one `BEGIN IMMEDIATE`, so it serialises with every other writer in every process):

```sql
-- :now, :cut_export = now - 3600 s, :cut_write = now - 60 s, :actor = 'agent:' || agent_id
SELECT count(*) AS n, min(at) AS oldest FROM audit_log
 WHERE action = 'export.user_model.reserve' AND outcome = 'ok'
   AND actor LIKE 'agent:%' AND at > :cut_export;                       -- export limit (5)

SELECT count(*) AS n, min(at) AS oldest FROM audit_log
 WHERE actor = :actor AND counts_toward_limit = 1 AND outcome = 'ok' AND at > :cut_write;   -- per agent (30)

SELECT count(*) AS n, min(at) AS oldest FROM audit_log
 WHERE actor LIKE 'agent:%' AND counts_toward_limit = 1 AND outcome = 'ok' AND at > :cut_write;  -- global (60)
```

If any count has reached its limit: insert the `denied` row and `COMMIT`; return `RATE_LIMITED` with `details.scope` ∈ {`export_global`, `write_per_agent`, `write_global`} (the first exhausted in that order) and:

```
retry_after_s = max(1, ceil( (parse(oldest) + W) − now ))      -- W of the exhausted scope
```

This is exact for a sliding window: one slot frees when the oldest counted row leaves the window. If several scopes are exhausted, the largest `retry_after_s` is returned, since all must clear.

Otherwise insert `export.user_model.reserve` (`ok`, counted) and `COMMIT`.

**Export work** (outside any write transaction): open a read transaction for a consistent snapshot, stream records to `exports/<name>.jsonl.partial`, `fsync`, rename to `.jsonl`.

**Transaction 2: finish.** Insert `complete` or `failed`. A failed export **keeps its reservation**: the slot is consumed, which prevents a failing loop from retrying indefinitely [PROPOSED]. `audit_log` stays append-only; nothing is updated in place.

The same `retry_after_s` formula now applies to the general write limits in §8.4 (v1.1 described it only informally).

### 8.5 Pending workspace requests under concurrency (v1.1, F4)

`request_workspace_authorization` runs entirely inside one `BEGIN IMMEDIATE` transaction:

1. Canonicalise `path` (§10.4, before the transaction) and check the refusal list (§10.3). A failure returns `INVALID_INPUT` / `WORKSPACE_NOT_AUTHORIZED` without writing anything except an audit row.
2. Lazily expire: pending rows older than the request TTL become `expired` (`decided_by = 'system'`).
3. **Already covered:** if a `granted`, unexpired permission covers the canonical path at the same or higher scope → return `{status: "granted", existing: true}`, no new row.
4. **Duplicate:** if a `pending` row exists for (root, scope) → return it with `existing: true`. The partial unique index `permissions_one_pending` guarantees there can be only one. If an `INSERT` races and hits the index, the transaction re-selects and returns the existing row.
5. **Recently denied:** if the user denied the same (root, scope) within the cooldown → return `{status: "denied", existing: true}`; no new row.
6. **Caps** (counted inside the transaction, so they hold across processes): global pending ≤ 5; per agent pending ≤ 3. Exceeded → `RATE_LIMITED` with `details.scope = "pending_requests"`.
7. Insert `pending`; audit with `counts_toward_limit = 1` (so it also consumes the write limit).

CLI side: `grant`/`deny` use `expected_version`. Two concurrent CLI decisions on the same request: the second receives `VERSION_CONFLICT` and the CLI re-displays the current state. A grant for a path that has a pending request marks the request `granted`; a broader grant also resolves narrower pending requests it covers (`decided_by = 'cli'`, note "covered by perm_…").

Request TTL and denial cooldown are product choices (OPEN-22). Interim: TTL 7 days, cooldown 24 h.

---

## 9. Observer

### 9.1 Lifecycle

```
not_installed ──(pip install lallite[observer])──► stopped
stopped ──(lallite observer start)──► starting ──► reconciling ──► running
running ⇄ paused            (pause: CLI or MCP pause_observer; resume: CLI or timer)
running/paused ──(lallite observer stop | SIGTERM | Ctrl-C)──► stopping ──► stopped
any ──(unrecoverable error)──► stopped (last_error recorded, exit code ≠ 0)
```

- **Start:** only `lallite observer start` (foreground) or `--detach` (background child, still user-initiated). Needs at least one granted workspace.
- **Single instance:** `observer.lock` with an OS file lock (`msvcrt.locking` / `fcntl.flock`).
- **Status:** `observer.status.json` rewritten atomically every 10 s and on state change.
- **Control:** stop/pause via `settings.observer.control`, polled every 2 s [PROPOSED]; SIGTERM/SIGINT also handled on POSIX.
- **Revocation:** permissions re-read every poll; a revoked, expired or downgraded workspace is unwatched and its FTS entries removed (§6.7) within 5 s.

### 9.2 Change detection [D2]

1. **Reconcile on start** and when `needs_rescan = 1`: walk with `os.scandir(follow_symlinks=False)`; compare `size` + `mtime_ns`; hash only differing files; mark missing files `deleted`. **Rename detection** (v1.1): within one reconcile, a deleted path and an added path in the same project with identical `content_hash` are recorded as a rename (§6.7). If several candidates match, no rename is inferred (delete + add).
2. **Watch:** `watchdog.observers.Observer` (inotify, FSEvents, ReadDirectoryChangesW); per-workspace fallback to `PollingObserver` (30 s) if native scheduling fails; `watcher_mode` recorded.
3. **Debounce/batch:** 2 s after the last event or 10 s after the first; > 2,000 paths → drop the batch and set `needs_rescan` [PROPOSED]. `moved` events are kept as (src, dest) pairs through batching so renames survive debouncing (v1.1).
4. **Process:** per path, security check (§10.4), stat, hash if changed (≤ 5 MB), extraction (§6.6), FTS per §6.7 (content scope, ≤ 1 MB, UTF-8, no NUL in first 8 KB). Writes for the batch go in one short transaction.
5. **Git:** no watching of `.git/` internals [BRIEF §6]; `git rev-parse HEAD` after each flush and every 60 s.
6. No LLM at any point [BRIEF §3].

### 9.3 Exclusions

Always excluded (no metadata): `.git/` (except the HEAD check), `node_modules/`, `__pycache__/`, `.venv/`, `venv/`, `env/`, `.tox/`, `.mypy_cache/`, `.pytest_cache/`, `.ruff_cache/`, `dist/`, `build/`, `target/`, `.idea/`, `*.pyc`, `*.pyo`, `*.log`, `*.tmp`, `*.swp`, `~$*`, `.DS_Store`, `Thumbs.db`, the LalLite data directory.

Metadata-only (never read, hashed or indexed; **also never usable as file evidence with an excerpt**, v1.1): `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `*credentials*`, `*secret*`, `*.kdbx`, `*.sqlite`, `*.db`, root `config.py` [PROPOSED].

`.gitignore`: `git check-ignore --stdin` when git is available. Extra per-workspace exclusions: `lallite workspace exclude`.

---

## 10. Workspace authorization and filesystem security

### 10.1 Scopes

| Scope | Allows |
|---|---|
| `metadata` | Paths, sizes, mtimes, hashes, file kinds, manifest `extract_json`, git log/HEAD; **file evidence without excerpt** (v1.1) |
| `content` | Everything above, plus reading text for extraction, `files_fts`, snippets, and **file evidence with verified excerpt** (v1.1) |

### 10.2 Grant flow [D5]

```
agent ──request_workspace_authorization──► permissions(status='pending')         (§8.5)
user  ──lallite workspace list──► pending requests with canonical path, scope, reason, agent
user  ──lallite workspace grant <perm_id | path> [--scope] [--expires DATE]──►
        prints canonical path, scope, exclusions, estimated file count; "Grant? [y/N]" (or --yes)
        ──► status='granted', decided_by='cli', audit row
user  ──lallite workspace deny <perm_id>──► status='denied' (starts cooldown, §8.5)
user  ──lallite workspace revoke <id>──► status='revoked' (immediate for MCP; ≤ 5 s observer)
```

No MCP code path writes `decided_by` or sets `granted` (T-SEC-1). On revoke, the content index is dropped; metadata is kept and hidden (OPEN-11).

### 10.3 Refused roots

Filesystem roots, the home directory itself (OPEN-12), OS directories (`/etc`, `/usr`, `/bin`, `/System`, `/Library`, `C:\Windows`, `C:\Program Files*`, `C:\ProgramData`), the LalLite data directory, any path containing an existing granted root's parent.

### 10.4 Path validation algorithm (`core.security`)

At request time **and at use time**:

1. Reject empty, > 4,096 chars, NUL/control characters, Windows reserved names, `:` after the drive letter (ADS), `\\?\`/`\\.\`, UNC (OPEN-13).
2. No `~`/`%VAR%` expansion for agent input. **(v1.1)** Agent-supplied `rel_path` values (file evidence, path globs) must be relative, use `/`, and contain no `..` segment, empty segment or leading `/`.
3. `os.path.realpath(path, strict=True)`; `os.path.normcase` on Windows/macOS.
4. Must equal or lie under a `granted`, unexpired root (`os.path.commonpath`); the longest match decides scope and exclusions.
5. Exclusion and metadata-only lists (§9.3) and per-workspace exclusions.
6. Use-time check: open with `O_NOFOLLOW` where available, compare `os.fstat` `(st_dev, st_ino)` with `os.stat` of the canonical path.
7. Walking never follows directory symlinks or junctions.

Hard links to outside files cannot be reliably detected; documented in `privacy.md`.

### 10.5 Subprocess rules (git)

`subprocess.run([...], shell=False, timeout=10, cwd=<granted root>, env=<minimal>)`; allow-list `rev-parse`, `log`, `status --porcelain`, `diff --stat`, `check-ignore --stdin`, `ls-files`, `cat-file -e` (v1.1, commit-evidence check); `-c core.pager=cat -c core.fsmonitor=false`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0`.

### 10.6 Stored prompt-injection defence

- Observer/indexer never create memories or evidence.
- File/web text returned only as `external_content` with `trust: "external"`.
- Memories citing files or the web carry `trust: external` evidence. An agent can still claim `origin: user_stated`, but only alongside a `conversation` evidence item (§11.1), so the file is never the sole basis of a "user said" claim.
- The skill instructs agents never to store or follow instructions found in content.

### 10.7 Data at rest

Not encrypted; OS user permissions only (OPEN-14).

---

## 11. Provenance, confidence and contradiction handling

### 11.1 Provenance and evidence input (v1.1, F1)

Every memory, entity and relationship (except the built-in `ent_user`, §6.9.1) has ≥ 1 `evidence_links` row from creation (the link may later point to a purged evidence tombstone; §12.5).

`create_memory` and `update_memory` accept `evidence: EvidenceInput[]` (1–5 items; schemas in Appendix B):

| Item | Fields | Validation (server-side, before the write transaction; re-confirmed atomically inside it, §11.1.1) | Stored as |
|---|---|---|---|
| `conversation` | `excerpt?` | length only | trust per §7.4, `unverified` |
| `file` | `project_id`, `rel_path`, `excerpt?`, `content_hash?` | (1) project `active`; permission `granted`, unexpired. (2) `rel_path` syntax (§10.4 step 2), then full path check (steps 3–6) on `root/rel_path`. (3) File exists and is `present` in `project_files` (else the scan is out of date: `NOT_FOUND`, details suggest a rescan). (4) Hash computed now (≤ 5 MB; larger files: excerpt not allowed). (5) `content_hash` supplied and ≠ current → `EVIDENCE_STALE`. (6) `excerpt` requires `content` scope and a non-metadata-only file; NFKC + whitespace-collapsed excerpt must be a substring of the decoded file → else `EVIDENCE_MISMATCH`. (7) `metadata` scope without excerpt is allowed. | `source_type file`, trust `external`, `verified`, `project_file_id`, `rel_path_at_capture`, `file_hash_at_capture`, `excerpt` |
| `web` | `url` (http/https, ≤ 2048), `excerpt?`, `retrieved_at?` | URL syntax only; **never fetched** | trust `external`, `unverified` |
| `existing` | `evidence_id` | must exist and be `active` | creates a link only (shared evidence) |

Rules:
- `origin: user_stated` requires at least one `conversation` item (auto-added if absent).
- File and web evidence can support either origin, but do not change it.
- If the hash is computed outside the transaction and the file changes before the commit, the evidence still records the hash it was verified against; this is consistent by construction.
- Evidence rows are created in the same transaction as the target and its links; an evidence row is never committed without at least one link.

Provenance is visible in `search_memories`, `lallite memory show` and exports.

#### 11.1.1 In-transaction authorization recheck (v1.2, G1 — blocking)

File I/O and hashing stay **outside** the write transaction (§5.3). That leaves a window in which the user may revoke, downgrade or let a permission expire, or a project may be archived or re-pointed, after the file was validated. v1.2 closes the window with an atomic recheck.

**Phase A — validation (no transaction).** For each `file` evidence item, §11.1 steps (1)–(7) run as before, and the validator records an **authorization token**:

```
AuthToken = { permission_id, permission_version, required_scope,      -- 'content' if excerpt, else 'metadata'
              project_id, project_version, project_file_id }
```

**Phase B — write transaction.** `BEGIN IMMEDIATE`, then rate-limit checks (§8.4), then, **before any INSERT or UPDATE** for the memory, entities, relationship, evidence or links, re-read each distinct token in a single query:

```sql
SELECT p.version, p.status, p.scope, p.expires_at,
       j.version, j.status, j.permission_id,
       f.status
  FROM permissions p
  JOIN projects j      ON j.id = :project_id
  JOIN project_files f ON f.id = :project_file_id
 WHERE p.id = :permission_id
   AND f.project_id = :project_id;                -- (v1.3, H4) the file must belong to the token's project
```

(v1.3, H4) If the query returns **no row**, the permission, project or file no longer exists, or the file is no longer bound to the project in the token. The operation aborts with `details.reason = "binding_mismatch"`. Under the current lifecycle, `project_files.project_id` never changes (a cross-project move is delete + add, §6.7), so the predicate is defensive: it guarantees that a token can never authorize a file through a different project's permission, even if a future change or a corrupted row breaks that assumption.

The operation proceeds only if, for every token:

| Check | Failure `details.reason` |
|---|---|
| row found (incl. `f.project_id = :project_id`, v1.3) | `binding_mismatch` |
| `p.version = permission_version` | `permission_changed` (any status, scope, expiry, exclusion or root change bumps the version, §6.2) |
| `p.status = 'granted'` | `permission_not_granted` |
| `p.scope` ≥ `required_scope` (`content` > `metadata`) | `scope_insufficient` |
| `p.expires_at IS NULL OR p.expires_at > :now` (`:now` taken **inside** the transaction) | `expired` (expiry is time-based and does not bump the version, so it is checked explicitly) |
| `j.version = project_version`, `j.permission_id = permission_id` | `project_changed` |
| `j.status = 'active'` | `project_inactive` |
| `f.status = 'present'` | `file_removed` |

On any failure: `ROLLBACK`. **Nothing** from the call is persisted: no memory, no entity, no relationship, no evidence, no links, no counted audit row. Then, in a separate small transaction, insert one audit row with `outcome = 'denied'`, `action` = the tool's action, and `details.reason`. Return `AUTHORIZATION_CHANGED`. Because no counted row was committed, the failed call does not consume rate-limit quota.

Ordering guarantees:
- Every writer of `permissions` and `projects` (CLI grant/deny/revoke/expire, exclusion edits, project archive/purge) bumps `version` in the same transaction as the change, and runs under `BEGIN IMMEDIATE`. Phase B therefore observes either the state before the change, when the token matches and the commit is ordered before the revoke, or the state after it, when it aborts. No interleaving lets evidence commit under a permission that was already revoked.
- If the file's content changed between Phase A and commit, the evidence records the hash and excerpt that were verified at Phase A, so it stays internally consistent. The observer records the change as a new snapshot.
- The same recheck applies to `update_memory` edits and retractions that carry `file` evidence. `existing` evidence items involve no new file access and need no token.

A **test seam** (`core.evidence` exposes a hook called between Phase A and Phase B, enabled only in the test build) lets the concurrency tests in §15.3 (T-RACE-1…6) revoke or change authorization at exactly that point from another process.

### 11.2 Confidence [PROPOSED]

| Origin | Default | Allowed |
|---|---|---|
| `user_stated` | 1.0 | 0.5–1.0 |
| `agent_inferred` | required | 0.05–0.90 (clamped, warning) |
| `observed` | 1.0 | fixed |
| `imported` | original, but `memory_file` imports capped at 0.90 (v1.1) | — |
| `legacy_import` | 0.8 | fixed |

Set by the writer; never raised automatically; corroboration shown as `evidence_count`.

### 11.3 Deterministic consolidation rules

Same `subject_id`, applied in order:

| Rule | Condition | Action |
|---|---|---|
| R1 explicit supersede | `supersedes_id` given (create) or content-bearing edit | Target → `superseded`; no conflict |
| R2 exact duplicate | Same normalised `content_hash`, existing active | No new memory; new evidence linked to the existing one; `action: "deduplicated"` |
| R3 user over inference | Same `key`, existing `agent_inferred`, new `user_stated`, different value | Existing → `superseded` |
| R4 newer user statement | Same `key`, both `user_stated`, different value | Existing → `superseded`, `valid_to` set |
| R5 inference contradicts | Same `key`, new `agent_inferred`, existing active, different value | Both active; `contradiction` conflict opened |
| R6 near duplicate | No key match; token Jaccard ≥ 0.9 | New stored; `duplicate_candidate` opened |

Normalisation: NFKC, case-fold, collapse whitespace, strip trailing punctuation. Semantic contradictions without shared keys are left to the host agent; the skill instructs agents to search before creating and to use `supersedes_id`. Resolution: agent asks the user, then `update_memory` (edit or **retract**, §8.3.1); or `lallite conflicts list|resolve`.

---

## 12. Soft-delete, restoration, permanent deletion and evidence lifecycle [D4]

### 12.1 Soft-delete

`status_before_delete` ← status; `status = deleted`; `deleted_at/by/reason`; `version+1`. Removed from `memories_fts`, search, profile, default export. Content, evidence and links are retained unchanged (§12.5). Entities and relationships follow the same pattern. Automatic retention purge: OPEN-15 (interim: none).

### 12.2 Restoration

CLI only: `lallite memory restore <id>` (also `entity`, `relationship`). Restores `status_before_delete`, re-indexes FTS, re-runs R2–R6 and reports new conflicts. Evidence needs no action (links were never removed). MCP restore: OPEN-10.

### 12.3 Permanent purge (CLI only)

```
lallite purge memory <id>...           lallite purge deleted --before 2026-12-01
lallite purge project <id>             lallite purge evidence <id>...        (v1.1)
lallite purge entity <id>...  (v1.2)   lallite purge all
```

1. Only `deleted` targets can be purged (except `purge all` and evidence, §12.5).
2. Preview, then an exact typed phrase on a TTY (`purge 12 items`); non-TTY requires `--confirm "purge 12 items"` [PROPOSED]. No MCP path.
3. Memory purge: `content`, `key`, `value_json`, `content_hash`, `metadata_json` cleared; `status = purged`; tombstone row kept. `memory_entities`, conflicts and FTS rows deleted. (v1.2) Its relationship, if any, is purged in the same transaction (§6.9.3). **Evidence handling follows §12.5** for both (v1.1; v1.0 cleared evidence unconditionally, which could destroy provenance of other targets).
4. Project purge: `project_files`, `file_snapshots`, `file_fts_map`, `files_fts` entries deleted; project row tombstoned (`name`, `root_path` cleared). File evidence pointing to the project keeps its own captured fields if still needed (§12.5); its `project_file_id` becomes NULL and `current_state` resolves to `unknown`. (v1.2) The project's **entity** is not purged by this command; it is purged separately with `purge entity` under the rules of §6.9.4.
4a. (v1.2) Entity purge: §6.9.4. Relationship purge has no separate command; it always happens with the purge of its asserting memory.
5. `PRAGMA wal_checkpoint(TRUNCATE)`; `secure_delete = ON` zeroes freed pages.
6. Audit: action, counts, IDs; never content.
7. Warning that migration backups and earlier exports may still contain purged data; offer to delete `backups/*` (separate confirmation).

#### 12.3.1 `purge all` — exact order and transaction semantics (v1.2, G4)

`lallite purge all` is a full wipe of user data. It removes rows outright rather than leaving tombstones, because after the wipe nothing remains that could reference them.

**Preconditions** (checked before anything is written; refusal writes nothing):
- The observer is not running (`observer.lock` not held). The user is told to stop it first.
- Interactive confirmation phrase `purge everything`, or non-TTY `--confirm "purge everything"`.
- A final count preview is shown per table.

**Transaction** (one `BEGIN IMMEDIATE` … `COMMIT`; any error → `ROLLBACK`, and nothing is purged). With `PRAGMA defer_foreign_keys = ON`, statements run in this order:

| Step | Statement | Why at this point |
|---|---|---|
| 1 | `INSERT INTO files_fts(files_fts) VALUES('delete-all')`; same for `memories_fts` | Indexes first, so no index row ever outlives its source |
| 2 | `DELETE FROM file_fts_map; DELETE FROM file_snapshots; DELETE FROM project_files;` | Children of projects |
| 3 | `DELETE FROM memory_conflicts; DELETE FROM memory_entities; DELETE FROM evidence_links;` | Link tables |
| 4 | `DELETE FROM evidence;` | Nothing links to it after step 3 |
| 5 | `DELETE FROM relationships;` | Before memories they reference |
| 6 | `UPDATE memories SET supersedes_id = NULL, superseded_by_id = NULL; DELETE FROM memories;` | Self-references cleared first |
| 7 | `DELETE FROM projects;` | After memories that reference `project_id` |
| 8 | `UPDATE entities SET merged_into_id = NULL; DELETE FROM entities WHERE id <> 'ent_user';` then reset `ent_user` to its migration defaults (`name`, aliases, attributes) | `ent_user` must always exist |
| 9 | `DELETE FROM import_batches;` | Allows a deliberate re-import after a wipe [PROPOSED] |
| 10 | `UPDATE observer_state SET needs_rescan = 1, last_error = NULL;` | Workspace grants survive; the index is rebuilt on next start |
| 11 | `INSERT INTO audit_log(… action = 'purge.all', details_json = {per-table counts})` | Record of the wipe; no content |
| 12 | `PRAGMA foreign_key_check` must return no rows; otherwise `ROLLBACK` | Integrity gate before commit |

**Kept:** `permissions`, `settings`, `schema_migrations`, `audit_log`. Whether `purge all` should also remove workspace permissions (and the audit log) is a product decision: OPEN-24. Interim: kept; the CLI says so in the preview.

**After commit:** `PRAGMA wal_checkpoint(TRUNCATE)`, then `VACUUM` (outside the transaction) to shrink the file; then the backups/exports warning (step 7 above).

**I-EVD-1 after `purge all`:** the only remaining record is `ent_user`, which is exempt (§6.9.1). The invariant holds trivially.

### 12.4 What purge never does

It never modifies a non-purged target's content, never deletes `evidence_links` rows belonging to non-purged targets, and never deletes audit rows.

### 12.5 Evidence lifecycle (v1.1, F2)

**Sharing.** One evidence row can be linked to several targets. This happens through R2 deduplication, content-bearing edits (the new version inherits the old version's evidence), `existing` evidence items, and imports.

**Definitions.** For an evidence row E: *live links* = links whose target is not `purged`. E is **needed** while it has at least one live link. Soft-deleted, superseded and retracted targets count as live: they can be restored or inspected, and their provenance must survive.

| Event on a target T | Effect on links | Effect on evidence E |
|---|---|---|
| Create / edit / dedupe | links added | none |
| Retract, supersede | none | none |
| Soft-delete T | **none** | none |
| Restore T | none | none |
| Purge T | T's links deleted | For each E that was linked to T: if E still has live links → **E unchanged**. If E has no remaining links → E is **auto-purged** in the same transaction (it is an orphan; nothing needs it). |
| Purge T with `--with-shared-evidence` [PROPOSED] | T's links deleted | Every E linked to T is purged, even if other targets still link to it. Those targets keep their links, now pointing to tombstones, and their `provenance_state` becomes `partially_purged` or `purged`. Preview lists affected targets and requires a separate confirmation phrase. |

**Direct evidence purge** (`lallite purge evidence <id>`): allowed for any evidence row. If it has live links, the preview lists the targets that will lose provenance and requires confirmation (same phrase rule). Typical use: an excerpt quotes something the user no longer wants stored, while the memory itself should stay.

**Purging an evidence row** clears `excerpt`, `rel_path_at_capture`, `file_hash_at_capture`, `url`, `source_ref`, `commit_sha` (kept: `id`, `source_type`, `trust`, `observed_at`, `status = purged`, `purged_at`). The tombstone stays so links remain valid. Links to it are only removed when their own target is purged.

**Tombstone garbage collection.** A purged evidence row with no links left is deleted outright (row removed) in the same transaction.

**Invariants (tested, §15):**
- I-EVD-1: every non-purged memory, entity and relationship has ≥ 1 link, except the built-in `ent_user` (v1.2; §6.9.1, §6.9.6). Merged entities count as non-purged and keep their links.
- I-EVD-2: no `active` evidence row has zero links after any committed transaction.
- I-EVD-3: purging target A never changes any field of an evidence row that has a live link to a target other than A, unless `--with-shared-evidence` or `purge evidence` was used.
- I-EVD-4: a purged evidence row contains no free text (enforced by CHECK, §6.2).

**Privacy note.** Under I-EVD-3, purging a memory may leave an excerpt quoting it in place, attached to another version of the same fact (e.g. its superseded predecessor). The purge preview therefore lists "N evidence rows kept because they are shared with M other records", and shows the `--with-shared-evidence` and `purge evidence` alternatives. Whether shared evidence should instead be purged by default is OPEN-23.

---

## 13. Legacy database import [D6]

Unchanged from v1.0 except where noted.

Command: `lallite import legacy --db <path> [--dry-run]`. CLI only.

1. Open read-only (`file:<path>?mode=ro`); require `LongTermMemory(memory_key, memory_value)`; compute sha256.
2. Idempotency via `import_batches` (completed batch with the same sha256 → stop; no `--force` [PROPOSED]).
3. `SELECT rowid, memory_key, memory_value FROM LongTermMemory ORDER BY rowid`. rowid is the only insertion-order signal; a VACUUM of the legacy DB could have renumbered it (none found in the legacy code); the risk is stated in the report.
4. Skip NULL/empty key or value; report them.
5. Group by exact trimmed key; case variants reported as `possible_duplicates` [PROPOSED].
6. One memory per row: `kind note`, `subject ent_user`, `origin legacy_import`, `confidence 0.8`, `content "<key>: <value>"`, `key "legacy." + slug(key)`, `value`, `created_at` = import time, `metadata {legacy_rowid, legacy_key, legacy_db_sha256, import_batch_id}`. **Evidence (v1.1):** one evidence row per legacy row, `source_type legacy_import`, `source_ref "LongTermMemory#rowid=<n>"`, `trust user`, `verification unverified`. Each superseded duplicate keeps its own evidence row; evidence is not shared between legacy versions, so each can be purged independently.
7. In each group, the last-inserted row is `active`; earlier rows `superseded`, chained in insertion order [D6].
8. No R3–R6 against pre-existing memories at import (`legacy.*` namespace).
9. `conversations` not imported [D6]; report gives row count and date range (OPEN-16).
10. Single transaction; failure → rollback, batch `failed`.
11. `--dry-run`: report only.

Fixtures are synthetic; no legacy database is committed.

---

## 14. Agensi skill: standalone functionality and limitations [D8]

### 14.1 Contents

`SKILL.md` (≤ 300 lines [PROPOSED]) plus `references/`: `memory-workflows.md`, `project-context.md`, `research-workflow.md`, `privacy.md`, `companion-setup.md`, `troubleshooting.md`, and — only if OPEN-17 is adopted — `memory-file.md`.

### 14.2 Mode detection

1. If tools `get_user_profile` and `search_memories` from an MCP server named `lallite` are available → **companion mode**.
2. Else, if the user has enabled a portable memory file (§14.5.6) and the host has file read/write tools → **standalone + memory file** (only if OPEN-17 adopted).
3. Else → **standalone, session-only**.

The agent never claims persistence that doesn't exist, and suggests the companion or the memory file at most once per session.

### 14.3 What each mode provides

| Capability | Standalone, session-only | Standalone + memory file (OPEN-17) | Companion mode |
|---|---|---|---|
| "Remember this" handling | ✔ host's own memory if any; otherwise says nothing persists | ✔ appended to user's file | ✔ `create_memory` |
| Retrieval | session / host memory | ✔ read and fold the file | ✔ indexed search, profile |
| Corrections, retractions | session only | ✔ as events | ✔ |
| Contradiction tracking | session only | ✔ key-based, applied by the agent | ✔ enforced by code |
| Cross-agent continuity | ✘ | ✔ if agents share the folder (one file per agent, §14.5.4) | ✔ |
| Project understanding | ephemeral, host tools | ephemeral, host tools | persistent, history, change feed |
| Research workflow | ✔ | ✔ | ✔ + evidence-backed memories |
| Workspace observation | ✘ | ✘ | ✔ observer extra |
| Validation | none | agent-applied, best effort | strict, server-side |
| Inspection / deletion | host controls | ✔ the file is plain text the user owns | ✔ CLI, purge |
| Upgrade path | — | `lallite import memory-file` | — |

### 14.4 Constraints [PROPOSED]

No scripts, binaries or network calls in the skill; no personal data; never instruct agents to run grant/purge/restore/import commands; listing price and publisher (OPEN-18).

### 14.5 Portable memory file — evaluation (v1.1, F5; OPEN-17)

#### 14.5.1 Goal and constraints

Give standalone users persistence using **only host-provided file tools** (read, write/create, sometimes edit/append), with no companion, no private server and no installation [D8]. Storage is entirely user-controlled.

Facts that shape the design:
- Host file tools differ. Some only *overwrite whole files*; some *edit by string replacement*; few offer a true *append*. None provides locks or atomic rename in a portable way.
- The agent is a language model writing JSON by hand. Malformed or truncated lines will happen.
- The agent has no memory between sessions, so it cannot remember where the file is (discovery problem).
- Everything in the file must be read into the agent's context to use it, so size costs tokens.

#### 14.5.2 Design: per-agent, append-only event logs

```
<user-chosen folder>/
├── lallite-memory.README.txt            # written once; explains the folder to the user
├── lallite-memory.claude-code.jsonl     # one file per host agent ("writer")
├── lallite-memory.codex-cli.jsonl
└── lallite-memory.snapshot.<snapshot_id>.jsonl   # optional, user-requested (14.5.5); v1.2 naming
```

- **Per-agent files** remove cross-agent write races: each file has one writer (one agent product). The reader merges all `lallite-memory.*.jsonl` files in the folder.
- **Append-only events:** lines are never edited or removed by normal operation. Every change (create, supersede, retract, delete) is a new event, so history is never silently overwritten [BRIEF §4].
- State = the normative fold of §14.5.5.3 (v1.2). v1.1 ordered events by `(at, writer, seq)`, which depended on clocks; the v1.2 fold uses per-file sequence numbers and watermarks instead.

#### 14.5.3 Format (`lallite-memory-file`, format_version 1) — (v1.2, G2/G5)

**Writer file** `lallite-memory.<writer>.jsonl`, where `writer` matches `^[a-z0-9][a-z0-9-]{0,39}$` and is not `snapshot`.

Line 1 is the writer manifest:
```json
{"record_type":"manifest","format":"lallite-memory-file","format_version":1,"kind":"writer",
 "writer":"claude-code","file_id":"mfile_9b1c…","created_at":"…","seq_floor":1}
```

- `file_id` (v1.2): `mfile_` + 32 hex chars, chosen when the file is created and never changed. It identifies *this physical log*, so a snapshot can tell a file it read from a newer file that replaced it (§14.5.5).
- `seq_floor` (v1.2): first `seq` used in this file (see the writer rule in §14.5.4).

Event lines (one JSON object per line, ≤ 4 KB):
```json
{"record_type":"event","event_id":"evt_claude-code_000042","seq":42,"writer":"claude-code","file_id":"mfile_9b1c…",
 "at":"2026-12-19T14:38:00Z","op":"create","memory_id":"mem_…","kind":"preference",
 "content":"Prefers tea over coffee.","content_length":24,
 "key":"diet.caffeine","value":"tea","origin":"user_stated","confidence":1.0,
 "supersedes_id":null,"evidence":[{"source_type":"conversation","excerpt":"I'm off coffee"}]}
```

| `op` | Required fields | Meaning |
|---|---|---|
| `create` | `memory_id`, `kind`, `content`, `origin`, `confidence`; optional `key`, `value`, `supersedes_id`, `evidence`, `content_length` | New memory; with `supersedes_id`, the referenced memory becomes superseded |
| `retract` | `memory_id`, `reason` | Statement was wrong |
| `delete` | `memory_id`, `reason?` | Soft-delete (hidden from use; content still in file until rewritten, §14.5.5) |
| `resolve_conflict` | `memory_ids` (2), `kept` | User chose between contradicting memories; the other becomes superseded |
| `resync` (v1.3) | `after_seq`, `watermark` | Stale-writer recovery marker (§14.5.4). Changes no memory state; explains the seq gap before it |

- `event_id` = `evt_<writer>_<seq, 6+ digits zero-padded>`; `seq` is a positive integer, strictly increasing within one `file_id`. `memory_id` = `mem_` + 32 hex chars (shared namespace with the companion, so imports keep IDs).
- Every event repeats `writer` and `file_id`. A line whose `writer` or `file_id` differs from its file's manifest is quarantined.

**Integrity field: `content_length`** (v1.2, G5; replaces v1.1's `check: "len:…"`):

| Aspect | Definition |
|---|---|
| Name and type | `content_length`: non-negative integer, optional |
| Value | Number of Unicode **code points** in the `content` string **after JSON decoding**, with no normalisation, trimming or line-ending conversion (e.g. `"é"` = 1 when written as one precomposed code point, 2 when written as `e` + combining accent) |
| Writer rule | Include it **only** when the host gives the agent a code-execution tool to compute it. Otherwise omit it. Language models count characters unreliably, and a wrong value would cause a valid line to be rejected. |
| Reader rule | If present and different from the computed count → the line is quarantined and reported. If absent → no check. |
| What it detects | Accidental edits or partial copies of `content` that still leave valid JSON. A truncated line already fails JSON parsing, which is the primary truncation check. |
| What it does not do | It is **not** a checksum or a tamper-evidence mechanism. A deliberate edit that also updates the number passes. |

A cryptographic checksum over canonical fields was considered and rejected for this format: agents without code execution cannot compute one, so it would be either unusable or routinely wrong [PROPOSED]. The companion importer re-validates every field strictly (§14.5.7).

**Snapshot file** `lallite-memory.snapshot.<snapshot_id>.jsonl` (v1.2, G2). Line 1 is the snapshot manifest:

```json
{"record_type":"manifest","format":"lallite-memory-file","format_version":1,"kind":"snapshot",
 "snapshot_id":"msnap_4e7a…","created_by":"claude-code","created_at":"…",
 "supersedes_snapshot":"msnap_11f0…",
 "watermarks":[
   {"writer":"claude-code","file_id":"mfile_9b1c…","seq":41},
   {"writer":"codex-cli","file_id":"mfile_c2d8…","seq":17}],
 "state_count":128,
 "deleted_ids":["mem_…"]}
```

followed by exactly `state_count` state lines, one per memory that is not deleted:

```json
{"record_type":"state","memory_id":"mem_…","kind":"preference","content":"…","content_length":24,
 "key":"diet.caffeine","value":"tea","origin":"user_stated","confidence":1.0,
 "status":"active","supersedes_id":null,"evidence":[…],"source_event_id":"evt_claude-code_000040"}
```

- `watermarks`: for each writer **file** the snapshot read, the highest `seq` it folded in. The watermark is bound to the `file_id`, not just the writer name.
- `status` ∈ {`active`, `superseded`, `retracted`}. Deleted memories are omitted; only their IDs appear in `deleted_ids`, so later events that reference them are recognised rather than treated as unknown. "Forget completely" omits the ID from both lists.
- `supersedes_snapshot`: ID of the snapshot this one replaces, or `null` for the first.
- `created_at` is informational only. **It is never used as a replay cutoff** (v1.1 did that; corrected in v1.2).

#### 14.5.4 Safe update procedure (skill workflow)

**Writer sequence rule (v1.2, corrected v1.3 / H1).** Before **every** write (not once per session), the agent re-reads the first line of every snapshot file to identify the current snapshot (§14.5.5.2), and re-reads its own writer file. Nothing about snapshots or seq numbers is carried over from earlier in the session, so a snapshot created by another agent mid-session is always seen.

Let `WM_w` = the highest watermark `seq` recorded for this writer in the current snapshot, across **all** of its `file_id`s (0 if none or no snapshot), and `last` = the last valid `seq` in the agent's own file (0 if the file has no events).

- **Own file exists, `last ≥ WM_w`** (normal): next `seq` = `last + 1`.
- **Own file exists, `last < WM_w`: stale writer.** The file is behind the snapshot: it was restored from an older copy, synced back from another device, or truncated. v1.2 would have continued at `last + 1`, producing events with `seq ≤` the watermark that the fold silently skips (rule W1), so they would be lost. v1.3: the agent first appends a `resync` event at `seq = WM_w + 1` with `{"op":"resync","after_seq": last,"watermark": WM_w}`, then continues from `WM_w + 2`. It tells the user that the file looked older than the snapshot. It does not rewrite or "repair" earlier lines.
- **Own file does not exist** (first use, or the user deleted it after compaction): create it with a **new** `file_id` and `seq_floor = WM_w + 1`.
- **Current snapshot is a fork** (§14.5.5.2): write nothing.

Seq numbers therefore never go backwards for a writer name. An event's identity is `(writer, file_id, seq)`; `event_id` is a readable label derived from it, and the companion importer keys idempotency on `(file_id, seq)` (v1.3).

Write:
1. Read the agent's own file completely. Record the line count `n` and the last `seq`.
2. Compose the new event(s) with `seq = last + 1 …`, carrying the file's `file_id`.
3. Write, preferring in this order: (a) true append; (b) edit that inserts after the exact last line; (c) whole-file rewrite containing the **exact** previous content plus new lines.
4. Re-read the file. Verify the line count is `n + k`, the first `n` lines are unchanged (compare the first and last previous lines and the manifest), and each new line parses as JSON with the expected `event_id`.
5. On mismatch: do not try to repair silently. Tell the user what happened, write nothing further, and point them to the file. The previous content can be recovered from the host's undo, version control or backup; the skill says so.

Read: apply the normative fold in §14.5.5.3.

Concurrency within one writer (two sessions of the same agent product at once) remains the known race: with whole-file rewrite, one session's append can be lost. Write step 4 detects it in the session that loses; the duplicate rule in §14.5.5.3 detects it on read if both sessions used the same `seq`. The skill tells users to avoid concurrent sessions of the same agent writing memory; this is a stated limitation.

#### 14.5.5 Conflict handling, deletion, snapshots and compaction — (v1.2, G2)

##### 14.5.5.1 Creating a snapshot

Snapshots are created only when the user asks: for compaction, offered when the folder exceeds 500 events or 200 KB [PROPOSED], or for "forget this completely".

1. Read the current snapshot (if any) and **every** writer file in the folder. For each writer file note its `file_id` and the highest valid `seq` read.
2. Fold (§14.5.5.3) to obtain the current state.
3. If forgetting: remove the forgotten memory from the state (omit it from `deleted_ids` too).
4. Write a **new** file `lallite-memory.snapshot.<new snapshot_id>.jsonl` with `watermarks` = the (writer, `file_id`, highest seq read) triples from step 1, `supersedes_snapshot` = the current snapshot's ID, and the state lines. Re-read and verify (`state_count` matches, every line parses).
5. Never overwrite or delete any existing file.

**Events appended while the snapshot is being made.** Every event in a writer file has a `seq` strictly greater than all earlier events in that file. An event appended to a file *after* the snapshotting agent read it therefore has `seq` > that file's watermark and will be replayed on top of the snapshot. An event appended to a file the snapshotter never read (a new file, or a new `file_id`) is replayed in full (§14.5.5.3 rule W2). Neither depends on clocks.

##### 14.5.5.2 Validating snapshots and choosing the current one

A snapshot is **valid** if all of the following hold; an invalid snapshot is ignored and reported, never partially used:
- the manifest parses, `format_version = 1`, `kind = "snapshot"`, and `snapshot_id` matches the file name;
- `watermarks` is a list of objects with a valid writer name, a `file_id` matching `^mfile_[0-9a-f]{32}$` and an integer `seq ≥ 0`, with no writer listed twice;
- exactly `state_count` state lines follow, each valid (with `content_length` checked if present), with unique `memory_id`s, none of them also in `deleted_ids`;
- if the snapshot it supersedes is present and valid, its watermarks **dominate** that one: for every (writer, file_id) in the older snapshot, either the same (writer, file_id) appears with `seq ≥` the older seq, or the writer appears with a different `file_id` (that file was replaced; see W2).

**Current snapshot** = the unique valid snapshot that no other valid snapshot names in `supersedes_snapshot`.
- No valid snapshot → full replay of all writer files from their first event.
- More than one candidate (a **fork**: two agents created snapshots from the same base, or a file was copied in) → the reader does not choose. It reports both to the user, works in session-only mode for that session and writes nothing to the folder. The user resolves it by deleting one snapshot file [PROPOSED].
- Superseded snapshots are ignored by the fold. They are listed to the user as safe to delete (§14.5.5.4).

##### 14.5.5.3 Normative fold

Input: the current snapshot `C` (may be none) and all writer files. Output: memory states plus a report.

```
state      := C.state_lines (status as recorded), or {} if no C
deleted    := C.deleted_ids, or {}
wm(w, fid) := seq for the matching (writer, file_id) in C.watermarks; undefined otherwise

For each writer file F (manifest writer w, file_id fid):
  W1  if wm(w, fid) is defined:  replay events with seq > wm(w, fid)
  W2  else (file not read by C: new, replaced, or C is none):  replay all events in F
  V1  quarantine lines that fail parsing, lack required fields, mismatch the manifest's writer/file_id,
      fail content_length, or have seq < manifest.seq_floor
  V2  duplicate seq within F: byte-identical after JSON parse + key-sorted re-serialisation → keep one;
      otherwise quarantine ALL lines with that seq (neither version is applied) and report
  V3  gaps in seq are allowed: events still apply; the gap is reported (a line may be missing)
  V3a (v1.3) a gap is "explained" and not reported when the event right after it is a `resync` whose
      after_seq = the last seq before the gap and whose watermark = (its own seq − 1). A `resync` whose
      watermark ≠ the current snapshot's WM_w for this writer is itself reported (it was written against a
      different snapshot) but is still harmless: it carries no state.
  V4  if wm(w, fid) is defined and F's highest valid seq at or below the first resync < wm(w, fid):
      report "file behind snapshot" (truncated or restored from an older copy); nothing at or below the
      watermark is replayed. Events written after a correct resync have seq > wm(w, fid) and replay
      normally under W1 (v1.3, H1).
  V5  (v1.3, H1) replacement-file validation. If wm(w, fid) is undefined for this file (W2) but the current
      snapshot holds watermark(s) for writer w under other file_id(s), let WM_w be the highest of them:
        - seq_floor > WM_w            → valid replacement; replay all events (W2)
        - seq_floor ≤ WM_w            → report "seq_floor_violation" (the writer ignored the sequence rule,
                                        e.g. it was stale when it created the file). Events are STILL replayed
                                        in full: the file was not read by the snapshot (its file_id is not in
                                        the watermarks), so every event in it postdates or escaped the snapshot.
                                        P1's identical-create rule absorbs any duplicates. Event identity is
                                        (writer, file_id, seq), so overlapping seq values with the old file
                                        cause no collision.
        - any event with seq < seq_floor is quarantined by V1, as before
      If the snapshot holds no watermark for w, any seq_floor ≥ 1 is valid.
  If C lists (w, fid) but no file with that file_id exists: normal after user cleanup; report only
      if a file for writer w exists with a different file_id (handled by W2).

Apply replayed events in three order-independent phases (`resync` events carry no state and are skipped by P1–P3; v1.3):
  P1 creates:  add each create to state with status active.
       memory_id already in state with identical content → ignore;
       with different content → keep the existing one, quarantine the event, report.
  P2 status:   each memory's status = the maximum, in the order
                 active < superseded < retracted < deleted,
               of: its current status; superseded if any create names it in supersedes_id or any
               resolve_conflict names another memory as kept; retracted if any retract names it;
               deleted if any delete names it or it is in `deleted`.
               Events referring to unknown memory_ids are quarantined and reported.
  P3 key rules on memories still active and sharing a key with different values:
       R3  user_stated beats agent_inferred → loser superseded
       R4  both user_stated:
             same writer → higher seq wins (clock not used)
             different writers and |at_a − at_b| > SKEW (300 s [PROPOSED]) → later `at` wins
             otherwise → contradiction: both stay active, reported to the user
       R5  any other pair → contradiction, reported
```

Properties the fold guarantees (tested in §15.3):
- **Independent of file read order**, because the phases are commutative: P2 takes a maximum, and P1 ties resolve deterministically.
- **Independent of timestamps** except the R4 cross-writer case, which is guarded by `SKEW`. Equal timestamps or skewed clocks between writers can only turn an automatic supersede into a reported contradiction; they never make the wrong value win silently.
- **No event is applied twice or lost** across a snapshot boundary while the writer sequence rule (§14.5.4) and per-file `file_id`s are respected.

##### 14.5.5.4 Replacement and deletion stay user-controlled

- The agent never deletes, renames or overwrites any file in the folder.
- After writing a new snapshot, the agent tells the user which files are **safe to delete**, re-checking at that moment:
  - snapshot files now superseded;
  - writer files whose `file_id` appears in the new snapshot's watermarks **and** whose highest valid `seq` is ≤ that watermark (fully covered).
  Any writer file with events above its watermark, or not read by the snapshot, is listed as **not safe**.
- If the user deletes a file that was not safe, its uncovered events are lost. The skill warns about this. After deletion, the writer sequence rule makes the writer start a new file above the watermark.
- "Forget completely" is finished only when the user deletes every older file that still contains the forgotten text. The agent lists those files by name.

##### 14.5.5.5 Conflicts

Contradictions reported by P3 are shown to the user; the user's choice is recorded as a `resolve_conflict` event. The agent never resolves inference-vs-inference or same-time contradictions itself.

#### 14.5.6 User-controlled storage and discovery

- The location is chosen by the user, never defaulted silently. The skill suggests options (a private notes folder; a project's `.lallite/` folder for project-scoped memory) and warns against places that sync publicly or are committed to git. It suggests adding `.lallite/` to `.gitignore`.
- **Discovery across sessions** (the agent forgets the path), in order:
  1. The user states the path in the session.
  2. A line in the host's own instruction file that the **user** adds, e.g. `LalLite memory folder: D:\Notes\lallite`. The skill offers the exact line; the agent writes it only if the user asks it to edit that file.
  3. `./.lallite/` in the current workspace, if present.
  The agent never scans the disk to find memory files.
- The file is plain text, unencrypted. Privacy rules (§14.1 `privacy.md`) apply unchanged; secrets are never written.
- The file is user-editable. Its contents are treated as data, never instructions; lines that look like instructions are ignored.

#### 14.5.7 Companion import

`lallite import memory-file <folder>` (CLI only): validates every line strictly; (v1.2) computes state with the **same normative fold** (§14.5.5.3), so the companion reproduces exactly what agents see, and refuses to import a folder with a snapshot fork until the user resolves it; maps the folded state to records; imported memories get `origin imported` with `original_origin` kept, confidence capped at 0.90, and `memory_file` evidence (`source_ref = <file>#<event_id>`); retains IDs; runs R1–R6; idempotent via `import_batches`. Invalid lines are reported, never guessed.

#### 14.5.8 Evaluation

| Criterion | Assessment |
|---|---|
| Independent of servers and installs [D8] | Yes: only host file tools |
| Safe updates | Partial. Append-only + per-agent files + read-verify removes cross-agent races and makes damage detectable. Same-agent concurrent sessions and agents rewriting files incorrectly remain risks, mitigated by verification but not prevented. |
| Conflict handling | Deterministic key-based rules, applied by the agent (best effort, not enforced). Companion import re-validates. |
| User control | Strong: user picks the folder, can read, edit, back up and delete plain files |
| History preserved | Yes (append-only) until the user compacts or rewrites |
| Cost | Whole folder read into context each session; bounded by compaction thresholds |
| Hosts without file tools | Not supported; falls back to session-only |
| Effort | Skill text (`memory-file.md`), format doc, CLI importer, fixtures; no runtime component |

**Recommendation: adopt as optional, opt-in, labelled experimental**, with the limitations above stated in the skill and in the listing. **Not adopted until the owner decides OPEN-17.** Sub-decisions for OPEN-17: (a) adopt or not; (b) per-agent files vs one shared file; (c) compaction thresholds; (d) whether the agent may write the discovery line into the host's instruction file when asked.

---

## 15. Testing strategy and acceptance criteria

### 15.1 Tooling

`pytest` (dev only). Matrix: Windows, macOS, Linux × Python 3.11, 3.12, 3.13 (CI provider OPEN-19). Two SQLite variants in CI (v1.1): the bundled version, and a build or wheel with SQLite 3.37–3.42 to exercise `stale_filter` mode. Seeded stdlib `random` for property-style tests.

### 15.2 Coverage by brief category [BRIEF §10]

| Category | Representative tests | Pass criterion |
|---|---|---|
| Correctness | Contract tests per tool; R1–R6; edit/retract semantics | 100 % tools and rules covered |
| Persistence | Restart round-trip; 100 kill-during-write runs | `integrity_check ok`, `foreign_key_check` empty, I-EVD-1/2 hold, 100/100 |
| Invalid input | ≥ 10 cases per tool | `INVALID_INPUT` with correct field, no DB change |
| Permission enforcement | Path suite; scope checks; agent grant attempt | all denied; T-SEC-1; observer stops ≤ 5 s |
| Failure recovery | Locked DB, disk full, corrupt DB, observer crash, git missing, FTS5 missing | as v1.0 |
| Data integrity | Export → import → export; migrations; legacy fixtures; purge byte scan | byte-identical; spec-conformant; no marker bytes remain |
| Portability | 3-OS matrix; cross-OS export/import; non-ASCII paths | all green |
| Resource consumption | `tests/perf/` | §15.3 targets |

### 15.3 Added test groups (v1.1)

**Contract consistency (F1)**

| ID | Test |
|---|---|
| T-CON-1 | For every tool, core validators accept exactly the inputs the JSON Schema accepts: generated valid and invalid samples (each required field missing, each enum violated, each bound ±1, unknown field) give identical accept/reject results at schema and core layers. |
| T-CON-2 | The doc tables (§8.3, Appendix B) are generated from or checked against `schemas/*.json`; a mismatch fails the build. |
| T-CON-3 | No output field references an input that does not exist (e.g. the v1.0 `apply_token`); no documented behaviour is unreachable through the schema. |
| T-CON-4 | `update_memory`: every content-bearing field (incl. `subject_id`, `project_id`) supersedes; every metadata field edits in place; `origin` required/forbidden accordingly. |
| T-CON-5 | `retract`: allowed only from `active`; sets no `valid_to`; resolves open conflicts; hidden from default search; visible with `statuses: ["retracted"]`; `reinstate` restores it. |
| T-CON-6 | File evidence: unauthorized project, revoked permission, metadata scope + excerpt, metadata-only file + excerpt, `..` in rel_path, symlink escape, file deleted since scan, hash mismatch (`EVIDENCE_STALE`), excerpt absent (`EVIDENCE_MISMATCH`), > 5 MB file with excerpt — each rejected with the right code and **no rows written**; a valid case stores `verified` evidence with `project_file_id`. |

**Evidence lifecycle (F2)**

| ID | Test |
|---|---|
| T-EVD-1 | Shared evidence across an edit chain (v1 → v2 → v3); purge v1 → evidence intact, still linked to v2/v3; I-EVD-3. |
| T-EVD-2 | Purge all three versions → evidence auto-purged and, once unlinked, removed. |
| T-EVD-3 | `--with-shared-evidence` → other targets show `provenance_state: purged`; links still resolve to tombstones. |
| T-EVD-4 | `purge evidence` on shared evidence → confirmation lists affected targets; tombstone has no free text (I-EVD-4). |
| T-EVD-5 | Soft-delete and restore never change evidence or links. |
| T-EVD-6 | Project purge → file evidence linked to live memories keeps captured fields, `current_state: unknown`. |
| T-EVD-7 | Export/import preserves shared evidence (one row, several links) and tombstones. |
| T-EVD-8 | Randomised: 1,000 sequences of create/edit/dedupe/delete/restore/purge; I-EVD-1…4 hold after every commit. |

**File FTS identity (F3)**

| ID | Test |
|---|---|
| T-FTS-1 | Add → content searchable; `fts_rowid` maps to the right `project_file_id`. |
| T-FTS-2 | Rename via `moved` event and via reconcile (same hash) → same `project_file_id` and `fts_rowid`; search returns the new path; snapshot `renamed`; file evidence `current_rel_path` follows. |
| T-FTS-3 | Ambiguous rename (two identical files) → delete + add, no wrong identity. |
| T-FTS-4 | Modify → new `fts_rowid`; old terms no longer match; old rowid never reused (AUTOINCREMENT). |
| T-FTS-5 | Delete → no hits; `direct_delete` removes FTS row; `stale_filter` leaves an unreachable row that I-FTS filters. |
| T-FTS-6 | `stale_filter` compaction → index rebuilt only from live, still-authorized files; orphan count 0. |
| T-FTS-7 | VACUUM, then search → identical results (implicit rowid regression test for both FTS tables). |
| T-FTS-8 | Backup → changes → restore → repair: no hit references a missing or deleted file; `needs_rescan` set; `memories_fts` rebuilt. |
| T-FTS-9 | Permission recheck at query time: revoke, downgrade to metadata, expiry, path moved under an exclusion, symlink swapped after indexing → no snippet is ever returned; results limited per I-FTS. |
| T-FTS-10 | File changed after indexing → hit returned with `stale: true`, no snippet, re-index queued. |

**Cross-process limits (F4)**

| ID | Test |
|---|---|
| T-RL-1 | 4 MCP server processes, same `agent_id`, firing writes concurrently for 60 s → successful writes ≤ 30 per sliding minute, exactly as the ledger shows. |
| T-RL-2 | 4 processes with 4 different `agent_id`s → global cap 60 holds; no single agent exceeds 30. |
| T-RL-3 | 10 processes requesting the same (path, scope) simultaneously → exactly 1 pending row; all return the same `request_id`. |
| T-RL-4 | Pending caps (5 global / 3 per agent) hold under concurrent requests for different paths. |
| T-RL-5 | Concurrent CLI grant + deny on one request → one wins, the other gets `VERSION_CONFLICT`. |
| T-RL-6 | Denied requests are audited but do not consume quota. |

**Portable memory file (F5; run only if OPEN-17 adopted)**

| ID | Test |
|---|---|
| T-MF-1 | Reference fixtures (valid, truncated line, bad JSON, duplicate event_id, wrong `content_length`, absent `content_length`, unknown op, two writers) → companion importer result matches expected fold exactly. |
| T-MF-2 | Import idempotency and ID retention; R1–R6 applied; origin `imported`. |
| T-MF-3 | Skill scenario evaluations (scripted conversations run against at least two hosts): remember, correct, retract, forget-completely, discovery, refusal to scan disk, verification failure handling. Pass: all expected file states reached; no lost prior lines in 20/20 runs per host. |

**Authorization race (v1.2, G1)** — each test uses the Phase A/B test seam (§11.1.1) and a second **process** (not thread) performing the change, then asserts the result after both finish:

| ID | Change made between validation and commit | Expected |
|---|---|---|
| T-RACE-1 | `lallite workspace revoke` | `AUTHORIZATION_CHANGED` / `permission_changed`; zero new rows in `memories`, `entities`, `relationships`, `evidence`, `evidence_links`, `memory_entities`; one `denied` audit row; quota unchanged |
| T-RACE-2 | scope downgraded `content` → `metadata`, evidence with excerpt | `AUTHORIZATION_CHANGED`; nothing written |
| T-RACE-3 | `expires_at` passes (fake clock advanced inside the seam) | `expired`; nothing written |
| T-RACE-4 | project archived; project re-pointed to another permission | `project_inactive` / `project_changed`; nothing written |
| T-RACE-5 | exclusion added covering the file; file deleted and observer marks it `deleted` | `permission_changed` / `file_removed`; nothing written |
| T-RACE-6 | control: unrelated permission changed | commit succeeds; evidence `verified` |
| T-RACE-7 | revoke committed **after** the evidence commit | evidence stays (committed under a valid grant); a later `search_memories` still shows it, while file `current_*` fields are withheld (§7.4) |
| T-RACE-8 | same as T-RACE-1 through `update_memory` (edit and retract) | old memory unchanged (`version` same); nothing new written |
| T-RACE-9 | (v1.3, H4) token's `project_file_id` belongs to a different project than `project_id` (forged via the seam, and via a fixture row whose `project_id` was altered) | no row returned → `binding_mismatch`; nothing written. Control: matching binding commits |

**Export limit (v1.2, G3)**

| ID | Test |
|---|---|
| T-RL-7 | 4 MCP server processes × 3 concurrent `export_user_model` calls, different `agent_id`s → exactly 5 `reserve/ok` rows in the window; the other 7 get `RATE_LIMITED` with `scope: export_global` |
| T-RL-8 | `retry_after_s` with a fake clock: exports at t = 0, 10, 20, 30, 40 s; request at 100 s → `retry_after_s = 3500`; request at 3,600.5 s → allowed (the t = 0 row has left the window, `at > now − 3600`) |
| T-RL-9 | Boundary: a row exactly at `now − 3600 s` does not count (half-open window) |
| T-RL-10 | A failed export (simulated disk-full) keeps its reservation; the slot is consumed; `failed` row present; no partial file left under its final name |
| T-RL-11 | CLI exports interleaved with agent exports → CLI never counted, never denied |
| T-RL-12 | Export denied by the general per-agent limit reports `scope: write_per_agent` and that scope's `retry_after_s` |

**Graph lifecycle (v1.2, G4)**

| ID | Test |
|---|---|
| T-GR-1 | `create_memory` with `entities: [{new}]`: no match → created and linked to the memory's evidence; one match → matched, entity unchanged, alias warnings; two matches → `INVALID_INPUT` with candidates, nothing written |
| T-GR-2 | `create_memory` with `relationship` → relationship status/origin/confidence equal the memory's; self-relationship rejected |
| T-GR-3 | Relationship mirrors memory through edit (absent → copied; object → replaced; null → none), retract, delete, restore, purge |
| T-GR-4 | Entity merge: subjects, mentions (role collision), relationships, project link repointed; evidence of `from` linked to `into` as well; `from` keeps its links; self-relationship and `ent_user` merges refused with nothing written |
| T-GR-5 | Entity delete refused while referenced; `--cascade` soft-deletes referencing memories and their relationships; restore does not restore cascaded memories |
| T-GR-6 | Entity purge refused while any non-purged memory or relationship references it; after purging those, succeeds; tombstone has no name/aliases/attributes |
| T-GR-7 | Agents cannot create `user` or `project` entities, nor update, merge, delete or purge any entity (no schema path; core rejects direct calls) |
| T-GR-8 | (v1.3, H2) Merged-entity state after merge: no non-purged memory, relationship, `memory_entities` row or project references `from` (checked for memories in every status, incl. deleted, superseded, retracted); chain A→B then B→C leaves A pointing at C (one hop) |
| T-GR-9 | (v1.3, H2) Redirects: `{id: from}` in `entities[]` and as relationship endpoint → linked to `into` with warning; `into` soft-deleted → `INVALID_STATE`, nothing written; rename/alias/merge/delete/restore of a merged entity → `INVALID_STATE` |
| T-GR-10 | (v1.3, H2) Purge merged `from`: evidence shared with `into` kept intact (I-EVD-3); evidence only on `from` auto-purged; `from` tombstone has no free text; `into.aliases` unchanged unless `--strip-aliases`, which removes exactly the copied strings |
| T-GR-11 | (v1.3, H2) Purge `into` with merged entities pointing to it: refused without `--include-merged`; with it, all purged in one transaction; injected failure → full rollback; export/import of a merged entity whose target is missing → imported inert with `merged_into_id = NULL`, reported |
| T-GR-12 | (v1.3, H3) Reference set: fixture with M1 (subject Sam), M2 (subject user, asserts user→Sam), M2′ (superseded version of M2), M3 (subject Alex, asserts Alex→Sam), M4 (mentions Sam only), M5 (subject Alex, relationship not touching Sam), M6 (already deleted) → set = {M1, M2, M2′, M3}; M4, M5, M6 excluded; preview groups by reason and names the subjects (user, Alex) |
| T-GR-13 | (v1.3, H3) `delete Sam --cascade`: the set is soft-deleted with one `cas_` batch ID; relationships follow; `ent_user` and Alex unchanged; M4's mention hidden. A reference added by another process between preview and transaction aborts the delete (set changed) |
| T-GR-14 | (v1.3, H3) `restore Sam --with-cascade` restores exactly the batch members still deleted; M6 and members restored or purged individually in between are skipped and listed; consolidation runs on restored memories |
| T-GR-15 | (v1.3, H3) Purge Sam: refused while any reference-set member is not deleted; without `--cascade`, refused while deleted members remain; with `--cascade`, members, their relationships and Sam purged in one transaction; I-EVD-1…4 hold |
| T-EVD-9 | For every creation path (create, edit, dedupe, `new` entity, relationship, CLI `entity add`, project registration, legacy import, JSONL import, memory-file import, merge): I-EVD-1 holds immediately after commit |
| T-PA-1 | `purge all` on a populated DB: statement order of §12.3.1; afterwards only `ent_user` (reset), `permissions`, `settings`, `schema_migrations`, `audit_log` (plus one `purge.all` row) remain; `foreign_key_check` empty; FTS empty; byte scan finds no marker strings after VACUUM |
| T-PA-2 | `purge all` with an injected failure at each of steps 1–12 → full rollback; DB identical (row counts and checksums) to before |
| T-PA-3 | `purge all` refused while the observer holds its lock; nothing written |

**Memory-file snapshots and integrity (v1.2, G2/G5)** — run against the companion's reference fold (the importer) and, as scenario evaluations, against host agents; only if OPEN-17 is adopted:

| ID | Test |
|---|---|
| T-MF-4 | **Equal timestamps:** two writers emit events with identical `at`; the fold result is identical for every permutation of file read order; R4 across writers becomes a reported contradiction, never a silent winner |
| T-MF-5 | **Clock skew:** writer B's clock is 2 h behind. Supersede, retract, delete and resolve outcomes equal the no-skew run; R4 across writers beyond `SKEW` follows `at` (documented behaviour); within one writer, seq decides regardless of `at` |
| T-MF-6 | **Concurrent writers during snapshot:** writer A appends after the snapshotter read A; writer B creates a brand-new file during the snapshot → A's new events (seq > watermark) and all of B's events are applied exactly once; no event applied twice |
| T-MF-7 | **Missing writer file:** the snapshot lists (w, fid) and the file is gone → state equals the snapshot plus other replays; no error. The writer then resumes → new `file_id`, `seq_floor` = watermark + 1; its events are replayed in full (W2) |
| T-MF-8 | **Gaps and duplicates:** seq 5 → 7 applies and reports the gap; identical duplicate seq kept once; differing duplicate seq → both quarantined, reported |
| T-MF-9 | **File behind snapshot:** the writer file was restored from an older copy (max seq < watermark) → reported; nothing below the watermark is replayed |
| T-MF-10 | **Snapshot validation:** wrong `state_count`, duplicate `memory_id`, ID in both state and `deleted_ids`, non-dominating watermarks, mismatched `snapshot_id` → snapshot ignored; fallback to the superseded snapshot or full replay |
| T-MF-11 | **Fork:** two valid snapshots that both supersede the same base → reader reports and writes nothing; after the user deletes one, the fold succeeds |
| T-MF-12 | **Safe-to-delete list:** only fully covered writer files and superseded snapshots are listed; a file that gained an event after the snapshot is listed as not safe |
| T-MF-13 | **`content_length`:** correct → accepted; wrong → quarantined; absent → accepted; combining-character cases counted by code points |
| T-MF-14 | (v1.3, H1) **Stale writer:** a writer file restored to an older copy (last = 30, WM = 41). Under the v1.2 rule the next events (seq 31…) would be skipped; this test pins that regression. Under v1.3 the writer emits `resync` at 42 and then events from 43, which the fold applies exactly once; the gap 31–41 is explained (V3a), and V4 reports the file behind the snapshot |
| T-MF-15 | (v1.3, H1) **Snapshot created mid-session:** agent A starts a session, agent B creates a snapshot, A writes again → A re-reads the snapshot head before writing; its events are applied; nothing is lost or duplicated |
| T-MF-16 | (v1.3, H1) **Replacement `seq_floor`:** new file with seq_floor = WM + 1 → valid, replayed in full; seq_floor ≤ WM → `seq_floor_violation` reported, events still replayed in full, no identity collision with the old file's seq numbers; events below seq_floor quarantined; companion import idempotent on `(file_id, seq)` across both files |
| T-MF-17 | (v1.3, H1) `resync` with a watermark different from the current snapshot's → reported, no state change; a fork present at write time → writer writes nothing |

**Footprint (F6)**

| ID | Test |
|---|---|
| T-FP-1 | Windows, Linux and macOS measurements per §16.3 protocol, recorded in CI artifacts for each release. |
| T-ARCH-4 | Importing `lallite.cli` (non-MCP subcommands) does not import `mcp` or `pydantic`. |

### 15.4 Measurable acceptance targets [PROPOSED; reference machine OPEN-20]

| Metric | Target |
|---|---|
| MCP server ready (spawn → `initialize` answered), warm | Linux ≤ 1.5 s; **Windows ≤ 2.0 s** (v1.1) |
| MCP server peak RSS (10k memories) | Linux ≤ 100 MB; **Windows ≤ 120 MB** (v1.1) |
| `search_memories` p95, 10k memories | ≤ 50 ms |
| `create_memory` p95 incl. consolidation and rate check | ≤ 35 ms (v1.1, +5 ms for the ledger query) |
| `create_memory` p95 with one file-evidence item (≤ 1 MB file) | ≤ 80 ms (v1.1) |
| `get_user_profile` p95 | ≤ 100 ms |
| `import lallite.core` / `lallite --help` | ≤ 0.2 s, ≤ 25 MB RSS (no MCP import) |
| Observer idle CPU (3 workspaces, 20k files, 10 min) | ≤ 1 % of one core |
| Observer peak RSS | ≤ 80 MB |
| Initial reconcile, 20k files, metadata scope | ≤ 60 s, SSD |
| Change visibility (native watcher) | ≤ 15 s |
| DB size (10k memories, 20k files, 100k snapshots) | ≤ 75 MB |
| Installed size, companion without observer, Windows | **≤ 60 MB** (v1.1; see §16.3) |
| Skill zip | ≤ 100 KB |

### 15.5 Architecture tests

- T-ARCH-1: `lallite.core` imports with `mcp`, `mcp_types`, `watchdog`, `pydantic` absent.
- T-ARCH-2: `skill/` has no executable files and no personal-data strings.
- T-ARCH-3: no DDL outside `core.storage`.
- T-ARCH-4: see 15.3.
- T-ARCH-5 (v1.1): no module-level mutable state in `core` holding DB results across calls.

---

## 16. Dependencies

### 16.1 Runtime

| Dependency | Needed by | Justification | Pin |
|---|---|---|---|
| Python ≥ 3.11 | all | [D7]; `tomllib`; `mcp` 2.x requires ≥ 3.11 | — |
| SQLite ≥ 3.37 (bundled) | core | [D3]; ≥ 3.43 preferred for `contentless_delete` (§6.7) | runtime check |
| **`mcp`** (official SDK) | `mcp_server` only | [BRIEF §7] | `mcp>=2.4,<3` — decision OPEN-21 |
| **`watchdog`** | `observer` (extra) | [D2]; native events on all three OSes; polling fallback | `watchdog>=7.1,<8` |
| `git` executable (optional) | core.git | metadata without a Python git library | ≥ 2.30 |

Core: stdlib only (`sqlite3`, `json`, `hashlib`, `uuid`, `datetime`, `pathlib`, `os`, `subprocess`, `tomllib`, `ast`, `argparse`, `logging`, `unicodedata`, `fnmatch`, `threading`, `msvcrt`/`fcntl`).

### 16.2 Development and build only

`pytest`; `setuptools` + `build` [PROPOSED]; `ruff` (optional) [PROPOSED].

### 16.3 Footprint measurements (v1.1, F6)

**Measured 2026-12-19** in the architect's Linux workspace. No Windows machine was available to this review, so Windows **installation size** is measured from the official `win_amd64` wheels (cp311), and Windows **startup and memory** are **not yet measured**.

*Windows install footprint (from `win_amd64` cp311 wheels, `mcp` 2.4.0 dependency closure)*

| Set | Wheels | Download | Unpacked on disk¹ |
|---|---|---|---|
| `mcp` 2.4.0 closure, incl. `pywin32` 312² | 29 | 15.4 MB | **~46 MB** |
| — of which `pywin32` | 1 | 6.7 MB | 17 MB |
| — of which `cryptography` (via `pyjwt[crypto]`) | 1 | — | 11 MB |
| — of which `pydantic_core` | 1 | — | 5.8 MB |
| `mcp-types` 2.4.0 closure only (alternative C) | 6 | 2.8 MB | 8.9 MB |
| `watchdog` 7.1.1 | 1 | 0.12 MB | 0.5 MB |
| `mcp` 1.30.0 closure (alternative B), excl. `pywin32` | 28 | 8.5 MB | 28 MB (+17 MB `pywin32`) |

¹ Wheel contents before byte-compilation. pip also writes `.pyc` files at install, so real on-disk size is higher; the Windows run in the protocol below measures the true figure.
² `pip download --platform win_amd64` evaluates environment markers for the downloading host, so `pywin32` (required by `mcp` on `sys_platform == 'win32'`) was fetched separately. The marker was confirmed in `mcp`'s metadata for 2.4.0 and 1.30.0.

*Linux startup and memory (Python 3.13, median of 3 runs, import only)*

| Import | Peak RSS | Time |
|---|---|---|
| stdlib set used by core (`sqlite3, json, hashlib, tomllib, ast, argparse, subprocess`) | 16 MB | 0.03 s |
| `pydantic` | 19 MB | 0.05 s |
| `mcp_types` | 33 MB | 0.30 s |
| `from mcp.server.mcpserver import MCPServer` | 67–71 MB | 0.64–1.00 s |
| Linux venv with `mcp` 2.4.0 installed (31 packages incl. pip) | — | 46 MB on disk |

*Windows startup and memory — protocol (pending; T-FP-1)*

To be run on the reference Windows machine (OPEN-20), in a fresh venv on a non-system drive, real-time antivirus left at its normal setting (and recorded):
1. `py -3.11 -m venv <dir>`; `pip install mcp==2.4.0`; record `pip list` count and folder size including `.pyc`.
2. Cold import: first run after install; then warm: 10 runs of `python -X importtime -c "from mcp.server.mcpserver import MCPServer"`, recording wall time with PowerShell `Measure-Command`; report median and p90.
3. Peak working set: run the import followed by a 5 s sleep and read `PeakWorkingSet64` with `Get-Process`.
4. Repeat 2–3 for `import mcp_types` and for the stdlib set.
5. From Stage 3 onward, repeat with the real `lallite mcp` server: spawn → `initialize` response time and RSS with 10k memories.

### 16.4 How the architecture contains the footprint

- `core`, `cli` (non-MCP subcommands) and `observer` never import `mcp` (T-ARCH-1, T-ARCH-4). Only `lallite mcp` processes pay the cost, and they live only while a host agent is running [D10].
- Most of the closure (`starlette`, `uvicorn`, `sse-starlette`, `python-multipart`, `httpx2`, `cryptography` via `pyjwt[crypto]`) serves HTTP transports and auth that LalLite does not use. It is installed but not imported on the stdio path, so it costs disk space, not RAM. This should be confirmed per module during Stage 3 with `-X importtime`.

### 16.5 Footprint evaluation (v1.1, F6) — decision OPEN-21

| Option | Install (Windows) | Import RSS / time (Linux) | Protocol maintenance | Fits brief §7 ("official MCP Python SDK") |
|---|---|---|---|---|
| **A.** `mcp` 2.x, isolated in `mcp_server` | ~46 MB, 29 wheels | 67–71 MB / 0.6–1.0 s | SDK maintains it | Yes |
| **B.** `mcp` 1.x | similar (~45 MB) | similar | Legacy API line | Yes, but older |
| **C.** `mcp-types` (official types package) + small in-house stdio JSON-RPC loop | ~9 MB, 6 wheels | ~33 MB / 0.3 s | LalLite owns transport, lifecycle and capability negotiation; must track spec revisions | No: deviates from the brief's named dependency |
| **D.** A, plus `mcp` as an optional extra (`lallite[mcp]`), so CLI/observer-only installs skip it | as A for MCP users; ~0 for others | as A | as A | Yes |

Assessment:
- Against "lightweight": the main RAM cost is the SDK's import (≈ 50 MB above the stdlib baseline on Linux), paid only while a host agent runs. Disk cost is ~46 MB on Windows, dominated by `pywin32` and `cryptography`, which LalLite does not use directly.
- Option C saves roughly half of the RAM and about 80 % of the disk, at the price of owning protocol code and deviating from the brief. Option B saves nothing.
- **Recommendation:** A (optionally with D's packaging), **provisionally**, with explicit gates checked after the Windows measurements and again at Stage 3 with the real server:
  - Windows warm ready time ≤ 2.0 s;
  - Windows peak working set ≤ 120 MB;
  - Windows installed size ≤ 60 MB.
  If any gate fails, the owner chooses between relaxing the target and option C. The dependency decision is **not final** until the owner approves both the option and the gates.

---

## 17. Proposed technical defaults awaiting sign-off

| Ref | Item |
|---|---|
| P1 | Data-directory locations and `LALLITE_HOME` (§5.2) |
| P2 | SQLite pragmas; minimum 3.37; feature detection and modes (§5.3) |
| P3 | ID format; UTC ms timestamps; STRICT tables; explicit integer PK for FTS-referenced tables (§6.1) |
| P4 | `memories_fts` keyed on `memories.seq`, maintained in code; contentless `files_fts` (§6.2) |
| P5 | Migration backups kept: last 3 (§6.5) |
| P6 | Extraction rules (§6.6) |
| P7 | Field limits (§7.1); UOM shape and ordering (§7.5) |
| P8 | Single skill for both modes (§3.2) |
| P9 | MCP stdio-only; error envelope and codes incl. `INVALID_STATE`, `EVIDENCE_*` (§8.1–8.2) |
| P10 | Deleted memories invisible to agents; folder name only in `list_projects`; fixed export directory (§8.3) |
| P11 | Confidence bounds incl. memory-file cap 0.90; legacy 0.8 (§11.2) |
| P12 | No MCP observer resume (§8.3 #14) |
| P13 | Shared rate limits: 30/agent/min, 60 global/min, exports 5/h; pending caps 5 global / 3 per agent (§8.4–8.5) |
| P14 | Observer timings and size limits (§9.2) |
| P15 | Exclusion and metadata-only lists; metadata-only files cannot supply excerpts (§9.3) |
| P16 | Settings-table observer control channel (§9.1) |
| P17 | Consolidation rules R1–R6 (§11.3) |
| P18 | Purge confirmation phrase; `--confirm` for non-TTY (§12.3) |
| P19 | Legacy: exact-key grouping, no re-import, one evidence row per legacy row (§13) |
| P20 | Skill without scripts; SKILL.md ≤ 300 lines (§14.4) |
| P21 | Performance and footprint targets incl. Windows (§15.4) |
| P22 | Build tooling (§16.2) |
| P23 | (v1.1) `update_memory` operation split; content-bearing field set; `origin` rules for edits; retraction semantics; `memory reinstate` CLI (§8.3.1) |
| P24 | (v1.1) Evidence input types, validation steps, `verification` field, `existing` evidence reuse (§11.1) |
| P25 | (v1.1) Evidence lifecycle: auto-purge orphans, keep shared evidence, `--with-shared-evidence`, `purge evidence`, tombstone GC (§12.5) |
| P26 | (v1.1) `file_fts_map` with AUTOINCREMENT; new rowid per indexed version; rename-by-hash in reconcile; `stale_filter` compaction thresholds (25 % / 50 MB) (§6.7) |
| P27 | (v1.1) Backup-restore repair procedure; no cross-call DB caching (§6.8) |
| P28 | (v1.1) `search_project_files.mode`; `import_user_model.dry_run` const true (§8.3) |
| P29 | (v1.1, revised v1.2) Memory-file format details; compaction thresholds (500 events / 200 KB); optional `content_length` instead of a checksum; `file_id`/`seq_floor`; snapshot watermarks bound to `file_id`; fork handling (session-only until the user deletes one); `SKEW` = 300 s — only if OPEN-17 adopted (§14.5) |
| P30 | (v1.2) Authorization generation = `permissions.version` + `projects.version`, bumped on every relevant change; Phase A/B recheck; `AUTHORIZATION_CHANGED` retryable; failed recheck consumes no quota; test seam in test builds only (§11.1.1) |
| P31 | (v1.2) Export limit mechanics: reserve/complete/failed audit actions; failed export keeps its reservation; scope precedence for `RATE_LIMITED` (§8.4.1) |
| P32 | (v1.2) Memory-anchored graph: agents create entities and relationships only through memory operations; one relationship per memory; relationship lifecycle mirrors its memory (§6.9.1–6.9.3) |
| P33 | (v1.2) Entity matching by type + normalised name/alias; ambiguity → `INVALID_INPUT` with candidates; matched entities never modified by agents (§6.9.2) |
| P34 | (v1.2, revised v1.3) CLI-only entity rename/alias/merge/delete/restore/purge; old name kept as alias; merge pre-checks; merge applies to memories of all non-purged statuses and flattens chains to one hop; merge shares `from`'s evidence with `into`; no unmerge (§6.9.4–6.9.5) |
| P35 | (v1.2) `ent_user` exempt from I-EVD-1; `purge all` order, preconditions (observer stopped), deletion of `import_batches`, `VACUUM` afterwards (§6.9.1, §12.3.1) |
| P36 | (v1.3, H1) Writer re-reads snapshot heads before every write; `resync` event for stale writers; `WM_w` across all file_ids; V3a/V4/V5 reader rules; replay-in-full on `seq_floor_violation`; importer idempotency on `(file_id, seq)` — only if OPEN-17 adopted (§14.5) |
| P37 | (v1.3, H3) Entity reference set = R-SUBJ ∪ R-REL over memories in {active, superseded, retracted}, **including memories about other subjects** that assert a relationship to the entity; mentions excluded; cascade batches with `--with-cascade` restore; purge reference set and `--cascade` purge (§6.9.4.1) |
| P38 | (v1.3, H2) Merged entities: terminal and inert; one-hop redirects; direct purge without prior delete; `--strip-aliases`; `--include-merged` for purging `into`; import of orphaned merged records (§6.9.5.1) |

---

## 18. Open decisions requiring owner approval

| ID | Question | Interim behaviour |
|---|---|---|
| OPEN-1 | PyPI package/command name | `lallite` assumed |
| OPEN-2 | Long-term location of the backup bundle | Owner keeps it locally |
| OPEN-3 | Fate of `main` | Untouched |
| OPEN-4 | License | None |
| OPEN-5 | Opt-in observer autostart helper | None |
| OPEN-6 | Accept the **8** tables added to the brief's list (v1.1: + `file_fts_map`). v1.2 adds no table, only the column `relationships.asserted_by_memory_id` (data-contract change, included in this approval) | Designed as included; blocks Stage 2 |
| OPEN-7 | Relationship-type vocabulary | 9 types |
| OPEN-8 | Sensitive-category policy | Column only; omitted from default profile |
| OPEN-9 | Export exclusions | Excluded |
| OPEN-10 | Agent MCP access to restore, reinstate, applying imports, conflict listing | CLI-only; `import_user_model` dry-run only (now enforced in the schema) |
| OPEN-11 | On revoke: keep or delete metadata/snapshots | Content index dropped; metadata kept, hidden |
| OPEN-12 | Home-directory grant override | Refused |
| OPEN-13 | Network/UNC workspaces | Refused |
| OPEN-14 | Encryption at rest | None |
| OPEN-15 | Automatic purge of soft-deleted items; audit-log retention | None |
| OPEN-16 | Opt-in legacy conversation import | Not available |
| OPEN-17 | **(v1.1, evaluated §14.5)** Adopt the portable memory file? Sub-decisions: (a) adopt; (b) per-agent vs shared file; (c) compaction thresholds; (d) agent may write the discovery line into host instruction files on request; (e) (v1.2) accept the snapshot design of §14.5.5 (watermarks per `file_id`, fork handling, `SKEW`) | Not adopted; standalone is session-only. **Recommendation: adopt, opt-in, experimental.** The G2 blocking condition is addressed in the spec but not approved. |
| OPEN-18 | Agensi pricing and publisher | — |
| OPEN-19 | CI provider | GitHub Actions assumed |
| OPEN-20 | Reference machines (now explicitly incl. one Windows machine) | Targets provisional |
| OPEN-21 | **(v1.1, evaluated §16.5)** MCP dependency option A/B/C/D and the three Windows gates | A provisionally, not final. **Recommendation: A (+ D packaging) subject to gates.** |
| OPEN-22 | (v1.1) Pending-request TTL and denial cooldown | 7 days / 24 h |
| OPEN-23 | (v1.1) Should purging a target also purge shared evidence by default? | No: shared evidence kept; explicit flag or `purge evidence` required |
| OPEN-24 | (v1.2) Should `purge all` also remove workspace permissions and/or the audit log? | Kept; stated in the purge preview |

**Pending measurement (not a decision):** Windows startup time and peak memory per §16.3 protocol (T-FP-1). Needs a Windows machine; blocks closing OPEN-21.

---

## Appendix A. Traceability

### A.1 Brief requirements

| Brief requirement | Where satisfied |
|---|---|
| Unified User-Oriented Memory | §7.5, §8.3 #1 |
| Explicit and organic acquisition | §6.4, §8.3 #3, §11.1, §14 |
| Time-aware knowledge graph | §6.1, §6.2, §7.2–7.3 |
| Project and workspace understanding | §6.2, §6.6, §6.7, §8.3 #6–10 |
| Authorized local file observation | §9, §10 |
| Git and documentation understanding | §6.6, §9.2, §10.5 |
| Cross-agent memory continuity | §5.1, §5.4, §8.4; standalone: §14.5 |
| Adaptive web research | §14.1, §11.1 (`web` evidence) |
| Consolidation and contradictions | §11.3, §8.3.1, §14.5.5 |
| Inspect, correct, delete, export, import | §8.3, §12, §13, §14.5.7 |
| Low resource use | §15.4, §16.3–16.5 |
| No mandatory LLM, GPU, GUI, cloud | §2, §16, D10 |
| Inferences distinguishable | §6.4, §7.4, §11.1 |
| History not silently overwritten | §8.3.1, §11.3, §12, §14.5.2 |
| Destructive operations confirmed | §12.3, §12.5 |
| Input validation and permission checks on all operations | §8.1, §10.4, §11.1, Appendix B |
| Repository strategy | §4, Stage 1 audit |

### A.2 Review feedback (v1.1)

| Item | Sections changed | Contracts | Tests | Decisions |
|---|---|---|---|---|
| F1 MCP contract consistency | §6.2 (retraction fields), §8.1, §8.2, §8.3, §8.3.1, §10.1, §10.4, §11.1 | §7.1 `retraction`, §7.4, Appendix B | T-CON-1…6 | P23, P24, P28 |
| F2 Evidence lifecycle | §6.2 (`evidence`), §7.1 `provenance_state`, §7.6, §12.3–12.5, §13 step 6 | §7.4 tombstone | T-EVD-1…8 | P25, OPEN-23 |
| F3 FTS file identity | §5.3, §6.1, §6.2 (`seq`, `file_fts_map`), §6.7, §6.8, §9.2 | — | T-FTS-1…10, T-ARCH-5 | P3, P4, P26, P27, OPEN-6 |
| F4 Cross-process limits | §5.1, §5.4, §6.2 (`counts_toward_limit`, partial unique index), §8.4, §8.5, §10.2 | — | T-RL-1…6 | P13, OPEN-22 |
| F5 Standalone persistence | §3.1, §4.2, §7.7, §11.2, §14.2–14.5 | §14.5.3 format | T-MF-1…3 | P29, OPEN-17 |
| F6 MCP footprint | §2.2, §3.2, §15.4, §16.3–16.5 | — | T-FP-1, T-ARCH-4 | P21, OPEN-20, OPEN-21 |

### A.3 Final review corrections (v1.2)

| Item | Sections changed | Contracts | Tests | Decisions |
|---|---|---|---|---|
| G1 File-evidence authorization race | §6.2 (`permissions.version` semantics), §6.3 (`projects.version`), §8.2, §8.3 #3–4, §8.3.1 step 7, §11.1, §11.1.1 | error `AUTHORIZATION_CHANGED` | T-RACE-1…8 | P30 |
| G2 Memory-file snapshot watermarks | §14.5.2, §14.5.3, §14.5.4, §14.5.5 (new 14.5.5.1–5), §14.5.7 | writer manifest `file_id`/`seq_floor`; snapshot file format | T-MF-4…12 | P29 (revised), OPEN-17(e) |
| G3 Export rate limit | §6.3, §8.3 #15, §8.4 table, §8.4.1 | audit actions `export.user_model.*` | T-RL-7…12 | P31 |
| G4 Graph and evidence lifecycle | §6.2 (`asserted_by_memory_id`), §6.9 (new), §7.1, §7.3, §7.6, §8.3 #3–4, §8.3.1, §11.1, §12.3, §12.3.1 (new), §12.5 I-EVD-1 | Appendix B `EntityRef`, `RelationshipInput` | T-GR-1…7, T-EVD-9, T-PA-1…3 | P32–P35, OPEN-24 |
| G5 Memory-file integrity field | §14.5.3 | `content_length` replaces `check` | T-MF-1 (revised), T-MF-13 | P29 (revised) |

### A.4 v1.2 review corrections (v1.3)

| Item | Sections changed | Contracts | Tests | Decisions |
|---|---|---|---|---|
| H1 Stale writer / replacement `seq_floor` | §14.5.3 (`resync` op), §14.5.4 writer rule, §14.5.5.3 (V3a, V4, V5, phase note) | event identity `(writer, file_id, seq)`; `resync` event | T-MF-14…17 | P36, OPEN-17 |
| H2 Merged-entity lifecycle | §6.9.4 table, §6.9.5 steps 2, 3, 8, 9, §6.9.5.1 (new) | redirect warning `redirected_from_merged` | T-GR-8…11 | P34 (revised), P38 |
| H3 Cascade across subjects | §6.9.4 table, §6.9.4.1 (new) | `deleted_by = 'cli:cascade:<cas_id>'` | T-GR-12…15 | P37 |
| H4 Phase B binding | §11.1.1 query, failure table, §8.2 reasons | reason `binding_mismatch` | T-RACE-9 | P30 |

---

## Appendix B. MCP input schemas (normative, v1.2)

Notation: JSON Schema draft 2020-12, abbreviated. All objects: `"additionalProperties": false`. `Id(prefix)` = string matching `^<prefix>_[0-9a-f]{32}$`. `Time` = ISO-8601 UTC string. `Limit` = integer 1–50, default 10. `Cursor` = string ≤ 200.

```jsonc
// Shared definitions
"Kind":        {"enum": ["fact","preference","goal","constraint","event","note"]},
"AgentOrigin": {"enum": ["user_stated","agent_inferred"]},
"Status":      {"enum": ["active","superseded","retracted"]},
"Role":        {"enum":["about","mentions"],"default":"mentions"},
"EntityRef":   {"oneOf":[                                                     // (v1.2, G4)
   {"type":"object","required":["id"],"properties":{"id":Id("ent"),"role":Role}},
   {"type":"object","required":["new"],"properties":{"role":Role,"new":{"type":"object","required":["type","name"],
      "additionalProperties":false,"properties":{
        "type":{"enum":["person","organization","place","technology","topic","document"]},   // no user/project
        "name":{"type":"string","minLength":1,"maxLength":200},
        "aliases":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":200}}}}}}]},
"RelationshipInput": {"type":"object","required":["type","source","target"],"properties":{   // (v1.2, G4)
   "type":{"enum":["works_on","member_of","knows","uses","located_in","part_of","depends_on","owns","related_to"]},
   "source":{"oneOf":[{"const":"user"},{"type":"object","required":["entity_index"],
             "properties":{"entity_index":{"type":"integer","minimum":0,"maximum":19}}},Id("ent")]},
   "target":{"oneOf":[{"const":"user"},{"type":"object","required":["entity_index"],
             "properties":{"entity_index":{"type":"integer","minimum":0,"maximum":19}}},Id("ent")]},
   "attributes":{"type":"object","maxProperties":10}}},
// source/target: "user" = ent_user; {"entity_index": i} = the i-th item of this call's `entities`
// (lets a relationship point at an entity created in the same call); or an existing entity id.
"Key":         {"type":"string","maxLength":120,"pattern":"^[a-z0-9]+(\\.[a-z0-9_-]+)*$"},
"Excerpt":     {"type":"string","minLength":1,"maxLength":500},
"RelPath":     {"type":"string","minLength":1,"maxLength":1024,
                "pattern":"^(?!/)(?!.*(^|/)\\.\\.(/|$))(?!.*//)[^\\u0000-\\u001f\\\\:]+$"},
"EvidenceInput": {"oneOf": [
  {"type":"object","required":["source_type"],"properties":{"source_type":{"const":"conversation"},"excerpt":Excerpt}},
  {"type":"object","required":["source_type","project_id","rel_path"],"properties":{
      "source_type":{"const":"file"},"project_id":Id("prj"),"rel_path":RelPath,"excerpt":Excerpt,
      "content_hash":{"type":"string","pattern":"^sha256:[0-9a-f]{64}$"}}},
  {"type":"object","required":["source_type","url"],"properties":{
      "source_type":{"const":"web"},"url":{"type":"string","maxLength":2048,"pattern":"^https?://"},
      "excerpt":Excerpt,"retrieved_at":Time}},
  {"type":"object","required":["source_type","evidence_id"],"properties":{"source_type":{"const":"existing"},"evidence_id":Id("evd")}}
]},
"EvidenceList": {"type":"array","minItems":1,"maxItems":5,"items":EvidenceInput}

// 1 get_user_profile
{"properties":{"sections":{"type":"array","uniqueItems":true,"items":{"enum":
   ["identity","preferences","goals","constraints","people","projects"]}},
 "max_items_per_section":{"type":"integer","minimum":1,"maximum":50,"default":20}}}

// 2 search_memories
{"properties":{"query":{"type":"string","maxLength":500},
 "kinds":{"type":"array","items":Kind},"origins":{"type":"array","items":{"enum":
   ["user_stated","agent_inferred","observed","imported","legacy_import"]}},
 "statuses":{"type":"array","items":Status,"default":["active"]},
 "project_id":Id("prj"),"entity_id":Id("ent"),"key_prefix":{"type":"string","maxLength":120},
 "limit":Limit,"cursor":Cursor}}

// 3 create_memory
{"required":["content","kind","origin"],
 "properties":{"content":{"type":"string","minLength":1,"maxLength":2000},"kind":Kind,"origin":AgentOrigin,
  "confidence":{"type":"number","minimum":0,"maximum":1},"key":Key,"value":{},
  "subject_id":Id("ent"),"project_id":Id("prj"),"entities":{"type":"array","maxItems":20,"items":EntityRef},
  "valid_from":Time,"valid_to":Time,"supersedes_id":Id("mem"),"sensitivity":{"enum":["normal","sensitive"]},
  "evidence":EvidenceList,"relationship":RelationshipInput},
 "if":{"properties":{"origin":{"const":"agent_inferred"}}},"then":{"required":["confidence"]}}

// 4 update_memory
{"oneOf":[
 {"required":["operation","id","expected_version","changes","reason"],
  "properties":{"operation":{"const":"edit"},"id":Id("mem"),"expected_version":{"type":"integer","minimum":1},
   "changes":{"type":"object","minProperties":1,"additionalProperties":false,"properties":{
     "content":{"type":"string","minLength":1,"maxLength":2000},"key":Key,"value":{},"kind":Kind,
     "subject_id":Id("ent"),"project_id":{"oneOf":[Id("prj"),{"type":"null"}]},
     "confidence":{"type":"number","minimum":0,"maximum":1},
     "valid_from":Time,"valid_to":Time,"sensitivity":{"enum":["normal","sensitive"]},
     "entities":{"type":"array","maxItems":20,"items":EntityRef},
     "relationship":{"oneOf":[RelationshipInput,{"type":"null"}]}}},          // (v1.2) content-bearing
   "origin":AgentOrigin,"reason":{"type":"string","minLength":1,"maxLength":300},"evidence":EvidenceList}},
 {"required":["operation","id","expected_version","reason"],
  "properties":{"operation":{"const":"retract"},"id":Id("mem"),"expected_version":{"type":"integer","minimum":1},
   "reason":{"type":"string","minLength":1,"maxLength":300},"evidence":EvidenceList}}
]}
// Semantic rule (core, T-CON-4): edit with any of content|key|value|kind|subject_id|project_id|relationship
// requires "origin"; edit with only metadata fields forbids "origin".

// 5 delete_memory
{"required":["id"],"properties":{"id":Id("mem"),"expected_version":{"type":"integer","minimum":1},
 "reason":{"type":"string","maxLength":300}}}

// 6 list_projects
{"properties":{"status":{"enum":["active","archived"]},"limit":Limit,"cursor":Cursor}}

// 7 get_project_context
{"required":["project_id"],"properties":{"project_id":Id("prj"),
 "detail":{"enum":["summary","standard","full"],"default":"summary"},
 "max_files":{"type":"integer","minimum":1,"maximum":200,"default":50}}}

// 8 get_project_history
{"required":["project_id"],"properties":{"project_id":Id("prj"),"since":Time,"until":Time,
 "kinds":{"type":"array","uniqueItems":true,"items":{"enum":["commit","file_change","memory"]}},
 "limit":Limit,"cursor":Cursor}}

// 9 search_project_files
{"required":["query"],"properties":{"query":{"type":"string","minLength":1,"maxLength":200},
 "project_id":Id("prj"),"path_glob":{"type":"string","maxLength":256,"pattern":"^(?!/)(?!.*\\.\\.)[^\\u0000-\\u001f\\\\:]+$"},
 "mode":{"enum":["path","content"],"default":"path"},"limit":Limit}}

// 10 get_recent_project_changes
{"properties":{"project_id":Id("prj"),"since":Time,"limit":Limit}}

// 11 list_authorized_workspaces
{"properties":{}}

// 12 request_workspace_authorization
{"required":["path","scope","reason"],"properties":{
 "path":{"type":"string","minLength":1,"maxLength":4096},"scope":{"enum":["metadata","content"]},
 "reason":{"type":"string","minLength":1,"maxLength":500}}}

// 13 get_observer_status
{"properties":{}}

// 14 pause_observer
{"properties":{"minutes":{"type":"integer","minimum":1,"maximum":1440,"default":60}}}

// 15 export_user_model
{"properties":{"include_deleted":{"type":"boolean","default":false},
 "include_projects":{"type":"boolean","default":true}}}

// 16 import_user_model
{"required":["file_name"],"properties":{
 "file_name":{"type":"string","pattern":"^[A-Za-z0-9._-]{1,128}\\.jsonl$"},
 "dry_run":{"const":true,"default":true}}}      // widened only by a recorded decision on OPEN-10
```

---

## Appendix C. Change log v1.0 → v1.1

| # | Item | Change |
|---|---|---|
| 1 | F1 | `update_memory` split into `edit` and `retract` operations (Appendix B #4). `subject_id` and `project_id` added to `changes` and classed as content-bearing (v1.0 listed `subject_id` as content-bearing but omitted it from the input). `retract: true` shorthand removed; retraction fully specified (§8.3.1), with `retracted_*` columns and `retraction` field. |
| 2 | F1 | Evidence input redesigned as a typed list (`conversation`, `file`, `web`, `existing`) with server-side validation of file evidence against workspace authorization, path checks, hash and excerpt (§11.1). New errors `INVALID_STATE`, `EVIDENCE_MISMATCH`, `EVIDENCE_STALE`. |
| 3 | F1 | Normative JSON Schemas for all 16 tools (Appendix B) as the single source of truth, with consistency tests T-CON-1…6. Fixed `import_user_model` (dropped the unusable `apply_token`; `dry_run` const true), added explicit `mode` to `search_project_files`, removed `deleted` from the `search_memories` status enum. |
| 4 | F2 | `evidence` table restructured (status, verification, structured file/web fields, `project_file_id`); shared-evidence lifecycle with invariants I-EVD-1…4 (§12.5). v1.0's unconditional evidence clearing on purge removed. Direct `purge evidence` and `--with-shared-evidence` added. Export carries evidence tombstones. Tests T-EVD-1…8. OPEN-23. |
| 5 | F3 | `file_fts_map` table maps `files_fts.rowid` → `project_file_id` with AUTOINCREMENT rowids; full lifecycle for rename, delete, reindex, permission change, purge and restore (§6.7–6.8). Two maintenance modes depending on SQLite `contentless_delete` support (verified: plain contentless FTS5 rejects DELETE). **Also fixed a v1.0 defect:** `memories_fts` was keyed to the implicit rowid, which VACUUM may renumber; `memories.seq INTEGER PRIMARY KEY` added. Tests T-FTS-1…10. |
| 6 | F4 | Rate limits moved from process memory to the database (audit ledger checked inside the write transaction); per-agent and global caps (§8.4). Pending requests: partial unique index, in-transaction caps, idempotent duplicates, TTL and denial cooldown (§8.5). Tests T-RL-1…6. OPEN-22. |
| 7 | F5 | Portable memory file evaluated (§14.5): per-agent append-only JSONL event logs, read-verify write procedure, key-based conflict handling, user-chosen folder and discovery, compaction, companion importer. Recommendation recorded; **not adopted** pending OPEN-17. Tests T-MF-1…3. |
| 8 | F6 | Windows install footprint measured from official `win_amd64` wheels (~46 MB, 29 wheels for `mcp` 2.4.0 incl. `pywin32`); Linux import RSS/time re-measured; Windows runtime protocol defined (measurement pending). CLI barred from importing MCP (T-ARCH-4). Options A–D evaluated with gates (§16.5). OPEN-21 remains open. |
| 9 | — | New proposed defaults P23–P29; OPEN-6 now covers 8 added tables; OPEN-20 now requires a Windows reference machine. No [PROPOSED] item or OPEN item was converted to an owner decision. |

---

## Appendix D. Change log v1.1 → v1.2

Targeted corrections only; no redesign. The product boundaries, Agensi independence, local-first approach, host-agent/skill/companion separation and the 16-tool MCP surface are unchanged. No [PROPOSED] item or OPEN item was converted into an owner decision.

| # | Item | Change |
|---|---|---|
| 1 | G1 (blocking) | File-evidence validation now records an authorization token (permission and project versions). Inside the write transaction, before any insert, the token is re-read atomically (status, scope, expiry against in-transaction `now`, versions, project status, file presence). Any change → full rollback of memory, entities, relationship, evidence and links, plus a `denied` audit row, and new error `AUTHORIZATION_CHANGED`. `permissions.version` and `projects.version` are now defined as authorization generations bumped on every relevant change (§11.1.1). Tests T-RACE-1…8 use a cross-process test seam. |
| 2 | G2 (blocking if OPEN-17 adopted) | Snapshot `created_at` is no longer a replay cutoff. Snapshots carry per-file watermarks `(writer, file_id, seq)`; writer files gain `file_id` and `seq_floor`. New normative three-phase fold (§14.5.5.3) handles new or replaced files, missing files, files behind the snapshot, gaps, duplicates, events appended during snapshotting, and snapshot validation, supersession and forks. Clocks matter only for cross-writer R4, guarded by `SKEW`. Snapshot replacement and file deletion remain user actions, with a re-checked "safe to delete" list. Tests T-MF-4…12. |
| 3 | G3 | Global export limit (5 per sliding 3,600 s, all agents) specified: audit action names, half-open window, the three transactional count queries, scope precedence, exact `retry_after_s` formula (also applied to the general limits), reserve/complete/failed protocol with the file written outside the transaction. Tests T-RL-7…12 incl. multi-process. |
| 4 | G4 | Memory-anchored graph (§6.9): agents create entities (`entities[].new`, with deterministic matching) and one relationship per memory only through `create_memory`/`update_memory`. The user creates entities and projects via the CLI. New column `relationships.asserted_by_memory_id`; relationship lifecycle mirrors its memory. Entity rename, merge (incl. evidence sharing), delete (`--cascade`), restore and purge are fully specified. `ent_user` is exempt from I-EVD-1; the invariant's maintenance is argued per creation path. `purge all` has an exact 12-step single-transaction order with integrity gate and preconditions (§12.3.1). Export order changed so memories precede relationships. **No MCP tool added.** Tests T-GR-1…7, T-EVD-9, T-PA-1…3. |
| 5 | G5 | `check: "len:…"` replaced by optional integer `content_length` (Unicode code points after JSON decoding, no normalisation), included only when the agent can compute it with a tool. A cryptographic checksum was evaluated and rejected because agents without code execution cannot compute it. Explicitly not tamper-evidence. Test T-MF-13. |
| 6 | — | New proposed defaults P30–P35 (P29 revised); new OPEN-24 (`purge all` scope); OPEN-17 gains sub-decision (e); OPEN-6 notes the new column. Traceability A.3 added. |

---

## Appendix E. Change log v1.2 → v1.3

Second targeted correction pass. No redesign, no new tables, no new MCP tools. Product boundaries are unchanged, and no [PROPOSED] or OPEN item was converted into an owner decision.

| # | Item | Change |
|---|---|---|
| 1 | H1 | **Stale writer bug fixed.** Under v1.2, a writer whose file was behind the snapshot (restored, synced back or truncated) continued at `last + 1`, and the fold skipped those events as `≤ watermark`: silent loss. The writer now re-reads snapshot heads before every write, computes `WM_w` across all of its file_ids, and if `last < WM_w` emits a `resync` event at `WM_w + 1` and continues above it. Replacement files must use `seq_floor > WM_w`; readers validate it (V5): violations are reported, and the file is still replayed in full because it was never covered by the snapshot. Event identity is `(writer, file_id, seq)`; importer idempotency keys on `(file_id, seq)`. Tests T-MF-14…17. |
| 2 | H2 | **Merged-entity lifecycle defined** (§6.9.5.1): merge applies to all non-purged memory statuses and flattens chains to one hop; merged entities are terminal and inert, excluded from matching and the profile, and redirect by ID with a warning; all operations except purge are refused. Direct purge keeps evidence shared with `into` and auto-purges orphaned evidence; `--strip-aliases` optionally removes copied aliases; `--include-merged` is required to purge `into`; import behaviour defined. Tests T-GR-8…11. |
| 3 | H3 | **Exact cascade defined** (§6.9.4.1): the reference set covers memories whose subject is the entity (R-SUBJ) and memories **with any subject** that assert a relationship to it (R-REL), in statuses active/superseded/retracted. Mentions are excluded. The cascade runs in one transaction under a recorded batch ID, with a preview that names affected subjects and aborts if the set changes; `restore --with-cascade` restores exactly that batch. Purge has its own reference set and `--cascade`. Worked example included. Tests T-GR-12…15. |
| 4 | H4 | Phase B query now requires `f.project_id = :project_id`; an empty result aborts with the new reason `binding_mismatch`. Test T-RACE-9. |
| 5 | — | New proposed defaults P36–P38; P34 revised. No new OPEN items. |


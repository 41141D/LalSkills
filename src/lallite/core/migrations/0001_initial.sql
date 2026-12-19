-- LalLite schema v1 (architecture v1.3 §6.2-6.3). Never edit after release; add a new migration.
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

-- Indexes (architecture §6.3)
CREATE INDEX memories_status_kind ON memories(status, kind);
CREATE INDEX memories_subject_key ON memories(subject_id, key, status);
CREATE INDEX memories_project ON memories(project_id, status);
CREATE INDEX memories_hash ON memories(content_hash);
CREATE INDEX relationships_source ON relationships(source_id, status);
CREATE INDEX relationships_target ON relationships(target_id, status);
CREATE INDEX relationships_memory ON relationships(asserted_by_memory_id);
CREATE INDEX project_files_project ON project_files(project_id, status);
CREATE INDEX project_files_hash ON project_files(project_id, content_hash);
CREATE INDEX file_snapshots_file ON file_snapshots(project_file_id, observed_at);
CREATE INDEX permissions_root ON permissions(root_path, status);
CREATE INDEX evidence_links_target ON evidence_links(target_type, target_id);
CREATE INDEX evidence_links_evidence ON evidence_links(evidence_id);
CREATE INDEX evidence_project_file ON evidence(project_file_id);
CREATE INDEX audit_at ON audit_log(at);
CREATE INDEX audit_rate ON audit_log(actor, counts_toward_limit, outcome, at);
CREATE INDEX audit_action ON audit_log(action, outcome, at);

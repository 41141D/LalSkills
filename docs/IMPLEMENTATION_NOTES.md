# Implementation notes — LalLite 0.1.2

Status of the implementation against `docs/LALLITE_ARCHITECTURE_v1.md` (v1.3). Proposed defaults (P-items) are used as provisional defaults, and OPEN items use their stated interim behaviour. **None has been converted into an owner decision.**

## Distribution decision (owner, 2026-12-19)

The owner asked for the skill and the full companion, publishable on Agensi, with the agent able to install the companion after the user agrees. Implemented as:
- `lallite-skill-full-<v>.zip`: skill + companion wheel in `lallite/assets/` (Agensi's format allows `assets/`). The skill stays fully usable without installing it (D8).
- `lallite-skill-<v>.zip`: text-only fallback, in case Agensi's security scan rejects bundled code.
- **Guided install** (`references/companion-setup.md`): offered at most once per session, run only after the user says yes, using only the bundled wheel. It never grants workspace access or starts the observer unasked. L11 names it as its single exception.

## Implemented

| Area | Spec | Code | Tests |
|---|---|---|---|
| Schema v1, migrations with checksums, pre-migration backups, `SCHEMA_TOO_NEW` / `SCHEMA_TAMPERED` | §6.1–6.5 | `core/store.py`, `core/migrations/0001_initial.sql` | `test_projects.py::test_backup_restore_repairs_index`, `test_portability.py` |
| Pragmas, WAL, `BEGIN IMMEDIATE` with retry, FTS detection, `contentless_delete` vs `stale_filter` | §5.3 | `core/store.py` | `test_projects.py` |
| Memory lifecycle: create, dedupe, supersede, edit (content / metadata), retract, delete, restore, reinstate, purge | §8.3, §8.3.1, §12 | `core/memory.py` | `test_memory.py` (21) |
| Consolidation R1–R6, conflicts auto-resolved on supersede/retract | §11.3 | `core/memory.py` | `test_memory.py` |
| Confidence bounds, origin rules | §11.2, §6.4 | `core/memory.py` | `test_memory.py` |
| Evidence inputs (conversation, file, web, existing), file verification, Phase A/B recheck incl. `binding_mismatch` | §11.1, §11.1.1 | `core/evidence.py` | `test_security.py` (T-RACE incl. cross-process revoke, downgrade, exclusion, archive, expiry, binding) |
| Shared-evidence lifecycle, I-EVD-1…4 | §12.5 | `core/evidence.py`, `core/memory.py` | `test_memory.py` incl. a randomised 60-step invariant check |
| Memory-anchored graph, entity matching, relationships mirror memories | §6.9.1–6.9.3 | `core/memory.py` | `test_graph.py` |
| Entity rename/alias/merge/delete (cascade incl. R-REL)/restore (`--with-cascade`)/purge, merged-entity lifecycle | §6.9.4–6.9.5.1 | `core/graph.py` | `test_graph.py` |
| Workspace permissions: agent request (idempotent, caps, cooldown, TTL), CLI grant/deny/revoke/exclude, refused roots, versions as authorization generation | §8.5, §10.2–10.3 | `core/security.py` | `test_security.py` |
| Path validation, rel_path rules, symlink skip, `O_NOFOLLOW` + identity check, exclusions, metadata-only files | §9.3, §10.4 | `core/security.py`, `core/projects.py` | `test_security.py` |
| Shared rate limits (per agent, global) and export limit with exact `retry_after_s` | §8.4, §8.4.1 | `core/security.py`, `core/portability.py` | `test_security.py` incl. 4-process tests |
| Projects, incremental indexing, extraction, FTS identity map, renames, stale snippets, compaction, git (read-only) | §6.6–6.7, §8.3 #6–10, §10.5 | `core/projects.py` | `test_projects.py` (12) |
| UOM profile (sensitive omitted by default) | §7.5 | `core/user_model.py` | `test_projects.py::test_profile_projection` |
| JSONL export/import (dry run, idempotent, re-keying, tombstones), legacy import, `purge all` | §7.6, §12.3.1, §13 | `core/portability.py` | `test_portability.py` |
| MCP server (16 tools, strict schemas, agent id from handshake, error envelope) | §8, Appendix B | `mcp_server/` | `test_mcp_and_arch.py` (stdio end-to-end) |
| CLI with typed confirmations | §2.1, §12.3 | `cli/main.py` | `test_observer_cli.py` |
| Observer: single instance, reconcile, batching, rename, pause/resume, revocation, no memories | §9 | `observer/` | `test_observer_cli.py` |
| Dependency boundaries: core imports without `mcp`/`watchdog`/`pydantic` | §2.2 | — | `test_mcp_and_arch.py::test_core_imports_without_mcp_or_watchdog` |
| Skill checks: tools and error codes match the code, admin commands user-framed, excluded features, personal data | §14 | `tools/skill_check.py` | `tests/test_skill_check.py` |

## Deviations and implementation choices

| # | Item | Why |
|---|---|---|
| 1 | `update_memory`'s schema has `"type": "object"` at the top level around its `oneOf` | MCP requires object-typed input schemas. Behaviour is unchanged. |
| 2 | The FTS virtual tables are created at runtime, not in `0001_initial.sql` | Their form depends on SQLite capabilities (§5.3). |
| 3 | R6 near-duplicate check uses the FTS index to pick 20 candidates | A full scan was O(n) per write; this keeps create p95 under 10 ms at 10k memories. |
| 4 | Legacy keys are slugged (`legacy.<slug>`), so case variants share a key | §13 keeps groups separate (separate active memories) and reports them as `possible_duplicates`. Later edits can resolve them. |
| 5 | Restoring a memory reports conflicts but does not supersede anything | Restores should not silently change other records. |
| 6 | A failed export keeps its reservation (P31) | As specified; prevents retry loops. |
| 7 | Purging a memory removes its open conflict rows | Conflicts reference content that no longer exists. |
| 8 | `lallite workspace grant <folder>` also registers the folder as a project and scans it (opt out with `--no-project`) | Saves a step; the grant itself is still explicit and confirmed. |
| 9 | Distribution of the companion inside the skill's `assets/` | Owner request (see above). |
| 10 | Secret refusal in core (`core/secrets.py`) | Not in the spec. Added in 0.1.1 as defence in depth for L5 after testing showed the companion relied on the agent alone. Patterns are specific to keep false positives rare (`tests/companion/test_secrets.py`). |

## Not implemented / limitations

- **Agensi delivery:** loading the skill through Agensi's agent connector returns the markdown files but not `assets/` (binary files are not served to agents). Since 0.1.2 the guided install falls back to the public wheel in `release/<version>/` with a pinned SHA-256.
- **No real-agent evaluation yet.** `tests/scenarios.json` (26 scenarios) has not been graded against live hosts.
- **Windows:** the code is written to be cross-platform (paths, `msvcrt` lock, detached observer flags), but **no tests have been run on Windows or macOS**. CI configuration is not included (OPEN-19).
- **Observer autostart** (OPEN-5) and **encryption at rest** (OPEN-14): not provided.
- **Portable memory file** (OPEN-17): not implemented.
- **Agent restore / import apply** (OPEN-10): CLI only, as interim.
- **Sensitive-category policy** (OPEN-8): agents mark `sensitive` per the skill; there is no automatic classification.
- `stale_filter` FTS mode (SQLite < 3.43) is implemented, but the CI matrix with an old SQLite was not run.
- The 30-second observer polling fallback is used when native watching fails; it was not exercised in tests.

## Measurements (Linux x86-64, Python 3.11, 2026-12-19)

| Metric | Result | Target (P21) |
|---|---|---|
| MCP server spawn → `initialize` answered, median of 5 (range) | 0.66 s (0.51–0.70) | ≤ 1.5 s |
| Peak RSS importing the MCP server | 68 MB | ≤ 100 MB |
| Peak RSS importing the core only | 19 MB | ≤ 25 MB |
| `lallite --help` | 0.04 s | ≤ 0.2 s |
| `create_memory` p95 at 10k memories | 9.7 ms | ≤ 35 ms |
| `search_memories` p95 at 10k memories | 9.1 ms | ≤ 50 ms |
| `get_user_profile` p95 at 10k memories | 17.1 ms | ≤ 100 ms |
| Database size, 10k memories | 14.7 MB | — |
| Installed venv (companion + observer + deps + pip) | 69 MB | Windows gate ≤ 60 MB is for Windows; not measured |
| Skill zips | 16.6 KB (text), 85 KB (full) | ≤ 100 KB text |

Windows startup and memory remain unmeasured (needs a Windows machine; §16.3 protocol).

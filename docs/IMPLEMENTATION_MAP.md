# LalLite — Implementation Map (Phase 0)

Source of truth: `docs/LALLITE_ARCHITECTURE_v1.md` (v1.3, 2026-12-19). This map does not change it.

## Starting state (verified 2026-12-19)

| Item | State |
|---|---|
| Repository | `41141D/ai-petApp`, full clone (not shallow), 11 commits |
| Starting branch / commit | `main` @ `9215b54` ("Update promptbuilder.py"), clean working tree |
| Backup | `ai-petApp-backup-2026-12-19.bundle`, kept **outside** the repository; `git bundle verify` passes; sha256 `7f119cf8deb2e4fa1c08a27491130fda4e52c16d9838c4bd88931b88d5d63c07` |
| D1 steps done | annotated tag `legacy-desktop-v1` → `9215b54`; branch `lallite-v2` created from `9215b54`; `main` untouched |
| Remote access | Read-only. This build environment cannot push to GitHub or create repositories; delivery is by git bundle (see `BUILD_LOG.md`). |
| Python | 3.11, 3.12, 3.13 available locally; `pytest` available |

## Requirements by phase

| Phase | Delivers | Binding sources | Depends on |
|---|---|---|---|
| 1 Skill | `skill/lallite/` (SKILL.md + 6 references), skill tests, scenario specs, `tools/package_skill.py`, packaged zip | D8, §14.1–14.4, privacy rules §10.6, error codes §8.2 | nothing (text only) |
| 2 Foundation | old app removed from tree, `pyproject.toml`, package skeleton, README, `.gitignore`, CI config, clean-install check | D1, D7, §4 | Phase 1 committed |
| 3 Storage + memory core | schema 0001, migrations, pragmas, IDs, clock, memory lifecycle, evidence, graph, conflicts, audit, backups | D3, D4, §6, §6.9, §7, §11, §12 | OPEN-6 (blocking), P-items as provisional |
| 4 UOM | deterministic profile projection, progressive retrieval | §7.5 | Phase 3 |
| 5 Projects + indexing | registry, permissions, path security, indexer, FTS mapping, git metadata, evidence race recheck | D5, §6.7, §10, §11.1.1 | Phase 3 |
| 6 CLI + MCP | 16 tools, schemas, errors, rate limits, CLI admin flows | §8, Appendix B | OPEN-10, OPEN-21 (blocking for the dependency) |
| 7 Observer | watchdog observer | D2, §9 | Phase 5 |
| 8 Legacy + portability | legacy import, JSONL export/import | D6, §7.6, §13 | Phase 3 |
| 9 Release readiness | full suites, measurements (incl. Windows), traceability | §15, §16 | all |

## Dependencies

- Skill: none.
- Core: Python ≥ 3.11 stdlib; SQLite ≥ 3.37; optional `git` binary.
- MCP server: `mcp>=2.4,<3`, provisional (OPEN-21).
- Observer: `watchdog>=7.1,<8` (D2).
- Dev: `pytest`.

## Blockers before the companion phases

| Blocker | Blocks | Interim used |
|---|---|---|
| OPEN-6 (added tables) | Phase 3 schema | none; owner approval required before committing schema |
| OPEN-8 (sensitive-category policy) | Phase 3/4 behaviour; skill wording | Skill uses the restrictive interim: don't store sensitive categories unless the user explicitly asks |
| OPEN-10 (agent restore/import) | Phase 6 tool schemas | CLI-only; `import_user_model` dry-run only |
| OPEN-21 (MCP SDK footprint) | Phase 6 dependency | provisional option A; Windows measurement pending |
| OPEN-17 (portable memory file) | skill scope | **Not adopted**: skill excludes the memory-file workflow |
| P1–P38 | all companion phases | used as provisional defaults, recorded as assumptions, not as ADRs |

## Milestones

| # | Milestone | Acceptance |
|---|---|---|
| M1 | Standalone skill | All skill tests pass; zip validated (contents, size ≤ 100 KB, no scripts, no personal data, links resolve); scenario specs cover the required situations |
| M2 | Repository foundation | Old app removed on `lallite-v2`; `pip install .` in a fresh 3.11 venv succeeds; `lallite --version`; CI config present |
| M3 | Schema + memory core | Migration tests, lifecycle tests, I-EVD invariants, concurrency tests (needs OPEN-6) |
| M4+ | As in the phase table | Per §15 test groups |

# LalLite build log

Commit hashes are filled in from `git log` after each commit; see the latest entry for the current state.

## 2026-12-19 — Session 1: Phase 0 and Phase 1 (M1, standalone skill)

**Starting state:** `main` @ `9215b54`, clean, 11 commits, full (non-shallow) clone. Backup bundle verified outside the repository (sha256 `7f119cf8…3c07`, see `IMPLEMENTATION_MAP.md`).

**Repository actions**
- `git tag -a legacy-desktop-v1 9215b54` (annotated).
- `git switch -c lallite-v2 9215b54`. `main` not modified.
- Commit identity for this build: `LalLite Build <build@lallite.invalid>` (placeholder; the owner may amend authorship before publishing).
- No push: this environment has read-only GitHub access (push refused, `gh` token invalid). Delivery is by git bundle.

**Phase 0:** `docs/IMPLEMENTATION_MAP.md` (requirements by phase, dependencies, blockers, milestones). Architecture v1.3 and the Stage 1 audit copied into `docs/`.

**Phase 1 deliverables**
- `skill/lallite/SKILL.md` (97 lines): three modes (companion / host memory / session-only), rules L1–L12, workflow index, companion tool quick reference covering all 16 tools, error handling, standalone behaviour, phrasing.
- `skill/lallite/references/`: `memory-workflows.md` (UOM dimensions, worth-remembering test, recall, write, inferences with a confidence guide, corrections edit/retract, forgetting per mode, conflicts, staleness, context card), `project-context.md`, `research-workflow.md`, `privacy.md`, `companion-setup.md`, `troubleshooting.md` (all 21 error codes of §8.2).
- `tools/skill_check.py`: static validator (stdlib). `tools/package_skill.py`: deterministic Agensi zip with post-build verification.
- `tests/skill/`: 36 tests; `scenarios.json` with 20 behavioural scenarios across all required categories; `README.md` with the manual host-evaluation protocol.

**Commands and results**
- `python3.11 -m venv .venv311 && pip install pytest` (outside repo).
- `.venv311/bin/python -m pytest tests/skill -q` → first run: 35 passed, **1 failed** (`test_detects_broken_section_link`: section links without a file path were not validated). Fixed the checker to resolve every `§Section` against the nearest named file or the current file; that exposed 7 real broken links in the skill (unqualified rows in the SKILL.md workflow table, headings with rule suffixes). Fixed the skill text. Re-run: **36 passed** (Python 3.11.x).
- Same suite with `LALLITE_PRIVATE_DENYLIST` pointing to an uncommitted file of real personal terms: **36 passed**; `tools/skill_check.py`: OK.
- `python3.13 -m pytest tests/skill -q`: **36 passed**.
- `tools/package_skill.py --version 0.1.0` → `dist/lallite-skill-0.1.0.zip`, 16,880 bytes, 7 entries, verified.

**Decisions and assumptions (not owner approvals)**
- OPEN-17 not adopted → no memory-file workflow in the skill (enforced by a check).
- OPEN-8 interim used in the skill: sensitive categories are stored only on explicit request and marked `sensitive`.
- The "context card" (a plain-text summary handed to the user in chat) is included in standalone modes. It is not storage and not the OPEN-17 file workflow; the skill says so. Flagged for owner review.
- The companion is not built yet; `companion-setup.md` says that if no release is published, the companion isn't available, and gives the planned commands (`lallite init`, `lallite mcp`, `lallite workspace grant`) as defined by the architecture. Package name (`lallite`) remains OPEN-1.
- The old desktop application files remain in the `lallite-v2` tree until Phase 2 removes them.

**Not done this session:** host-agent behavioural evaluations of the scenarios; Phase 2 onward.

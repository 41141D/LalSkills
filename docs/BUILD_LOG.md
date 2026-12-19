# Build log

## 2026-12-19 — skill 0.1.0 (standalone)
- Commit `7c69d35`: clean `main` with the standalone skill, validator, packager, 35 tests.

## 2026-12-19 — companion 0.1.0
- Commit `331c884`: core, CLI, MCP server, observer, 92 companion tests.
  - Defect found by tests and fixed before commit: the Phase A/B test seam fired inside the write transaction, so a concurrent revoke waited for the lock instead of racing. Moved to the end of Phase A.
  - Defect found by tests and fixed: superseding a memory left its open conflicts open.
- Skill restored to three modes (companion / host memory / session-only), guided install added (L11 exception), companion setup and troubleshooting references restored; validator now checks tools and error codes against the code.
- Packaging: `--with-companion` bundles the wheel in `assets/`.
- Guided install verified end to end on Linux from the zip: venv install from `assets/`, `init`, `doctor` (integrity OK), MCP session with 16 tools, a real save.
- R6 near-duplicate search switched to FTS candidates (performance at 10k memories).
- Test runs: Python 3.11.18 — 133 passed; Python 3.13.18 — 133 passed; private deny-list scan — passed.

## 2026-12-19 — 0.1.1 (testing the published skill)
- Loaded the live Agensi listing through the Agensi connector: SKILL.md and references match the repository; `assets/` (the wheel) is not served to agents.
- Ran an end-to-end session against a fresh install from the release zip: remember, correction (supersede), conflict and retraction, forget (soft delete), workspace request then user grant, prompt-injection text marked external, `.env` neither searchable nor quotable, rate limit at 30 writes with `retry_after_s`. All behaved as specified.
- Defect: the companion stored an API key sent by an agent. Fixed with `core/secrets.py`. A first version flagged long decimal numbers as card numbers (caught by the randomised lifecycle test); the card rule now requires a card prefix and excludes decimals.
- Tests: 152 passed on Python 3.11 and 3.13.

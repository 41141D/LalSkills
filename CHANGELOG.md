# Changelog

## 0.1.2 — 2026-12-19

- The companion wheel is published in the public repository (`release/0.1.2/`). The guided install uses it, with a SHA-256 check, when the skill has no local `assets/` folder (for example when loaded through Agensi's agent connector, which serves only text files). No code changes.

## 0.1.1 — 2026-12-19

- Companion refuses text that looks like a credential (API keys and tokens, private keys, password assignments, card numbers) in memory content, values and evidence excerpts: `INVALID_INPUT` with `reason: looks_like_secret`. Defence in depth for skill rule L5; found by testing the published skill.

## 0.1.0 (companion) — 2026-12-19

Local companion: SQLite store, `lallite` CLI, MCP server with 16 tools, optional observer, JSONL export/import, legacy import. Skill gains companion mode and a guided install. Two release zips: `lallite-skill-full` (with the bundled companion) and `lallite-skill` (text only).

## 0.1.0 — 2026-12-19

First release of the standalone LalLite skill: rules L1–L12, host-memory and session-only modes, entry format, corrections, forgetting, conflicts, staleness, context cards, project handoffs, research workflow and privacy rules. Static validator, deterministic packager, 20 scenario specifications.

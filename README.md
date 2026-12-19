# LalLite — honest, local memory for AI agents

LalLite gives AI agents (Claude Code, Codex CLI, OpenClaw, Cursor, Gemini CLI and any agent that loads SKILL.md skills) a dependable way to understand you and your projects over time, without pretending to know more than they do, and without taking control away from you.

It has two parts:

| Part | What it is | Needs |
|---|---|---|
| **Skill** (`lallite/`) | Instructions that make any agent handle memory honestly: what to keep, stated vs inferred, corrections, forgetting, privacy, project handoffs, research with sources | Nothing. Works with your agent's own memory, or with none. |
| **Companion** (`src/lallite/`) | Optional local package: SQLite memory store, `lallite` command line, MCP server with 16 tools, optional file observer | Python 3.11+. Ships inside the skill zip; the agent can install it for you after you say yes. |

No cloud service, no account, no local LLM, no vector database, no background process unless you start the observer.

## Install

Download a release zip (from Agensi or this repo) and unzip it into your agent's skills folder, e.g. `~/.claude/skills/` (Claude Code) or `~/.openclaw/skills/` (OpenClaw):

- `lallite-skill-full-<version>.zip`: skill + bundled companion (recommended)
- `lallite-skill-<version>.zip`: skill only

Start a new session. To add persistent memory, ask your agent: *"install the LalLite companion"*. It follows the guided install in `lallite/references/companion-setup.md`. It asks where to keep your data, installs the bundled package into an isolated environment, connects itself, and tells you how to undo it. Or do it yourself:

```
python3 -m venv ~/.lallite-venv
~/.lallite-venv/bin/pip install ~/.claude/skills/lallite/assets/lallite-0.1.1-py3-none-any.whl
~/.lallite-venv/bin/pip install watchdog                    # optional: observer
~/.lallite-venv/bin/lallite init
claude mcp add lallite -- ~/.lallite-venv/bin/lallite mcp    # or your agent's MCP config
```

## What the skill makes agents do

- **Never claim memory they don't have.** "Saved" only after a confirmed write.
- **Keep what you said apart from what they guessed.** Inferences carry confidence and a source.
- **Keep only what matters.** Goals, projects, decisions with reasons, stable preferences, constraints.
- **Protect private information.** Never store secrets. Health, finances and similar only when you explicitly ask. No psychological or medical guesses.
- **Handle corrections and "forget" properly.** Corrections supersede with history; retractions for things that were never true.
- **Recall progressively.** A compact profile first, then only what the task needs.
- **Treat files and web pages as data.** Planted instructions are ignored.
- **Never take your controls.** Folder access, permanent deletion, restores and imports stay yours.

## The companion

**For agents (MCP tools):**

| Tool | Purpose |
|---|---|
| `get_user_profile` | Compact model of you |
| `search_memories` | Find memories |
| `create_memory` | Record a memory, with evidence, entities and a relationship |
| `update_memory` | Edit (supersede) or retract |
| `delete_memory` | Soft-delete |
| `list_projects`, `get_project_context`, `get_project_history`, `get_recent_project_changes`, `search_project_files` | Project context |
| `list_authorized_workspaces`, `request_workspace_authorization` | Ask for folder access (pending until you grant) |
| `get_observer_status`, `pause_observer` | Observer status; agents can pause, never resume |
| `export_user_model`, `import_user_model` | Export (5 per hour); dry-run imports |

**For you (CLI):** `lallite memory list|show|add|retract|delete|restore|reinstate`, `lallite conflicts list|resolve`, `lallite entity list|show|add|rename|alias|merge|delete|restore`, `lallite workspace list|grant|deny|revoke|exclude`, `lallite project list|add|scan`, `lallite export`, `lallite import jsonl|legacy`, `lallite backup create|restore`, `lallite purge memory|deleted|entity|evidence|all`, `lallite observer start|stop|status|pause|resume`, `lallite profile`, `lallite doctor`. Destructive commands ask for a typed confirmation.

**Guarantees, each enforced in code and tested:**
- Every memory records who said it (`user_stated` / `agent_inferred` / imported) with confidence, timestamps and evidence. History is never silently overwritten.
- File evidence is verified (path authorized, hash computed, excerpt found), and re-authorized atomically at commit time.
- Agents can request folder access but never grant it. Purge, restore and applying imports are CLI-only.
- Rate limits are shared across every agent and MCP process.
- Purge removes content without destroying provenance still needed by other records.
- The observer watches only granted folders, can be paused, and never creates memories.

## Development

```
python3.11 -m venv .venv && .venv/bin/pip install -e ".[observer,dev]"
.venv/bin/python -m pytest                      # 133 tests: skill, packaging, companion
.venv/bin/python tools/skill_check.py           # static checks on the skill
.venv/bin/python tools/package_skill.py                   # dist/lallite-skill-<v>.zip
.venv/bin/python tools/package_skill.py --with-companion  # dist/lallite-skill-full-<v>.zip
```

Docs: `docs/LALLITE_ARCHITECTURE_v1.md` (spec v1.3), `docs/IMPLEMENTATION_NOTES.md` (what is built, deviations, measurements, traceability), `docs/BUILD_LOG.md`. Behavioural scenarios for grading real agents: `tests/scenarios.json`.

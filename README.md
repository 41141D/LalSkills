# LalLite — an honest memory skill for AI agents

LalLite is a [SKILL.md](https://www.agensi.io/learn/what-is-skill-md) skill that teaches an AI agent how to remember, recall, correct and forget things about you and your projects, without pretending to know more than it does.

It needs **no installation, server or account**. It works with whatever memory your agent already has, and works correctly when it has none.

## What it does

- **Knows what it can actually keep.** If your agent has a memory feature, LalLite uses it well. If not, it says plainly that nothing will persist and never claims "I'll remember that next time".
- **Keeps what you said apart from what it guessed.** Statements are marked *stated*; conclusions are *inferred*, with a confidence and a source.
- **Keeps only what matters.** Goals, projects, decisions and their reasons, stable preferences, constraints. Not passing remarks or moods.
- **Protects private information.** Never stores secrets; stores health, finances and similar details only when you explicitly ask; never makes psychological or medical guesses about you.
- **Handles corrections and "forget".** Corrections replace entries instead of piling up; "forget that" is acted on immediately, with an honest account of what was and wasn't removed.
- **Recalls progressively.** Uses only what changes the answer; no reciting your memory back at you.
- **Supports project continuity.** Rebuilds project context from the project itself and writes handoff notes when you pause or switch agents.
- **Treats files and web pages as data.** Ignores instructions planted in READMEs, web pages or stored notes.

## Install

Download `lallite-skill-<version>.zip` (from Agensi or this repo's releases), unzip it, and put the `lallite` folder in your agent's skills folder, for example:

| Agent | Skills folder |
|---|---|
| Claude Code | `~/.claude/skills/` |
| OpenClaw | `~/.openclaw/skills/` |
| Others | see your agent's documentation for SKILL.md skills |

Start a new session. The skill loads when it's relevant: when you ask the agent to remember or forget something, when your context would change an answer, or when you pick up a project.

## What's inside

```
lallite/
├── SKILL.md                       # rules L1–L12, modes, workflow index
└── references/
    ├── memory-workflows.md        # what to keep, entry format, corrections, forgetting, conflicts
    ├── project-context.md         # rebuilding context, handoff notes
    ├── research-workflow.md       # research with sources; what's worth keeping
    └── privacy.md                 # what never to store, sensitive data, external content
```

No scripts, no network calls, nothing to run.

## Development

Requires Python 3.11+ and `pytest`.

```
python -m pytest tests                 # validator + packaging + scenario-spec tests
python tools/skill_check.py            # static checks on the skill
python tools/package_skill.py --version 0.1.0   # builds dist/lallite-skill-0.1.0.zip (deterministic, verified)
```

`tests/scenarios.json` describes 20 behavioural scenarios (conflicting memories, stale preferences, uncertain inferences, sensitive information, corrections, missing persistence, failing tools, project handoffs, prompt injection…). The test suite checks the scenario specifications; grading a real agent against them is manual: give the agent only the listed tools, send the turns, and mark each `must` / `must_not`.

To scan for real names without committing them, list them one per line in a file outside the repository and set `LALLITE_PRIVATE_DENYLIST` to its path before running the tests.

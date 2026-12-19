# The LalLite companion

The skill works on its own. The optional companion adds persistent memory shared by every agent on the user's computer, project tracking, and an optional file observer. It is a Python package shipped inside this skill (`assets/lallite-<version>-py3-none-any.whl`, next to `SKILL.md`) and published with each release in the project's public repository. Everything stays on the user's computer: no account, no cloud service, no background process unless the user starts the observer.

## When to offer it

Offer it **once per session at most**, and only when persistence would clearly help: the user asks you to remember things across sessions, works on a long project, or uses several agents. Never pressure, never imply it is required. If the user declines, don't bring it up again in this session.

Suggested wording:

> I can keep memory across sessions and agents if you install LalLite's local companion. It's a small Python package that comes with this skill (about 70 MB with its dependencies, Python 3.11 or newer), stores data in a folder you choose, and needs no account. Want me to install it?

## Guided install

Do this **only after the user says yes**, and only if you have a shell. Run each step, check its output, and stop at the first failure, telling the user what failed. Don't improvise other system changes (L11).

1. **Check Python.** `python3 --version` (on Windows, `py -3 --version`). It must be 3.11 or newer. If not, stop and tell the user they need Python 3.11+ first.
2. **Find the package.** If this skill is on disk, it is in the `assets/` folder next to `SKILL.md`, e.g. `~/.claude/skills/lallite/assets/lallite-0.1.2-py3-none-any.whl`; use that exact path. If there is no `assets/` folder (for example, the skill was loaded through a marketplace connector), use the public release instead, with its checksum so pip verifies it:
   `https://github.com/41141D/LalSkills/raw/main/release/0.1.2/lallite-0.1.2-py3-none-any.whl#sha256=8cf72a61362594b817950bd0ff2041a4e042b5a0d37bfef0648f77290d0aa686`
   Don't use any other source. Call this `<wheel>`.
3. **Ask where to keep the data** (one question). Suggest the default (`~/.local/share/lallite` on Linux, `~/Library/Application Support/LalLite` on macOS, `%LOCALAPPDATA%\LalLite` on Windows) and accept any folder the user names, for example one on a drive with more space. Call it `<data>`.
4. **Ask whether they want the observer** (optional; it watches project folders the user grants, only while they run it). Default: no.
5. **Install into an isolated environment:**
   - If `pipx` is available: `pipx install "<wheel>"`, and for the observer also `pipx inject lallite watchdog`.
   - Otherwise: `python3 -m venv "<data>/venv"`, then `"<data>/venv/bin/pip" install "<wheel>"` (Windows: `"<data>\venv\Scripts\pip"`), and for the observer `... pip install watchdog`. The command is then `"<data>/venv/bin/lallite"` (Windows: `"<data>\venv\Scripts\lallite.exe"`). Call the command `<lallite>`.
6. **Initialise and check:** `<lallite> --data-dir "<data>" init`, then `<lallite> --data-dir "<data>" doctor`. `integrity_ok` must be true.
7. **Connect your host** to the MCP server. The command is `<lallite> --data-dir "<data>" mcp`.
   - Claude Code: `claude mcp add lallite -- <lallite> --data-dir "<data>" mcp`
   - Hosts with an `mcpServers` JSON file: add `{"lallite": {"command": "<lallite>", "args": ["--data-dir", "<data>", "mcp"]}}` under `mcpServers`, after showing the user the exact change.
   - Other hosts: give the user the command and point them to the host's MCP documentation.
8. **Report** in a few lines: what was installed and where, the data folder, the host change, and that the tools appear after restarting the session.
9. **Tell the user how to undo it:** `pipx uninstall lallite` (or delete `<data>/venv`), remove the MCP entry (`claude mcp remove lallite`), and delete `<data>` if they want the data gone.

Not part of the install, even if convenient:
- **Granting folder access.** The user runs `lallite --data-dir "<data>" workspace grant <folder>` themselves when they want agents to see a project. You may give them the command.
- **Starting the observer.** Only if the user explicitly asks: `<lallite> --data-dir "<data>" observer start --detach`. Stopping it is `observer stop`.

## Commands the user runs

| Purpose | Command |
|---|---|
| Let agents see a project | `lallite workspace grant <folder> --scope metadata` (or `--scope content` to allow reading file text) |
| Approve an agent's access request | `lallite workspace grant <request id>` |
| Remove access | `lallite workspace revoke <id>` |
| See or fix memories | `lallite memory list`, `lallite memory show <id>`, `lallite memory restore <id>` |
| Remove for good | `lallite purge memory <id>` (asks for a typed confirmation) |
| Export / import | `lallite export`, `lallite import jsonl <file>` |
| Bring in old Lal memories | `lallite import legacy --db <path to the old Lal database> --dry-run` |
| Observer | `lallite observer start`, `lallite observer status`, `lallite observer stop` |

Add `--data-dir "<data>"` if the data folder isn't the default.

## Moving from standalone to companion

If the user kept context cards or handoff notes, they can paste them into a session once the companion is connected. Store what they confirm as `user_stated`, and the rest as `agent_inferred`.

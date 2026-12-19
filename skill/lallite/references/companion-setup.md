# The optional LalLite companion

The skill works on its own. The companion adds persistent memory that several agents can share, project tracking and an optional file observer, all stored locally on the user's computer. Use this file to explain it when the user asks, or once per session when persistence would clearly help. Never imply it is required.

## What it is

- A Python package (Python 3.11 or newer) with a local SQLite database, a command-line tool (`lallite`) and an MCP server (`lallite mcp`) that agents connect to.
- No account, no cloud service, no background process unless the user starts the observer.
- Data stays in a local folder (configurable with `LALLITE_HOME`).

**Availability:** the companion is distributed separately from this skill. If the user can't find a published release, it isn't available yet. Say so plainly rather than guessing install commands.

## Setup steps the user performs

Give these to the user; they are run on the user's computer, by the user.

1. Install the package, following the release's instructions (typically `pipx install lallite`, or `pip install lallite` in a virtual environment). The optional observer is the `lallite[observer]` extra.
2. Initialise the data folder: `lallite init`. To keep data off a nearly full system drive, set `LALLITE_HOME` first.
3. Connect the agent. The command the host runs is `lallite mcp` (stdio). Common forms:
   - Many hosts use an `mcpServers` JSON entry:
     ```json
     {"mcpServers": {"lallite": {"command": "lallite", "args": ["mcp"]}}}
     ```
   - Claude Code: `claude mcp add lallite -- lallite mcp`
   - Other hosts: see the host's MCP documentation; the server name should be `lallite`.
4. Restart the agent session so the tools appear.
5. Optional, to let agents see a project: `lallite workspace grant <path> --scope metadata` (or `content` to allow reading file text). The user can revoke it any time with `lallite workspace revoke <id>`.
6. Optional observer: `lallite observer start`. It only watches granted folders, shows its status, and stops with `lallite observer stop`.

## What changes for you in companion mode

- Use the tools in `SKILL.md` §Companion mode. Confirm saves only from tool results (L1).
- The first time in a session, `get_user_profile` gives you the compact picture.
- You can request workspace access, pause the observer, soft-delete, and dry-run imports. You cannot grant access, resume the observer, restore, purge or apply imports; those are the user's local commands (L11).

## Moving from standalone to companion

If the user kept context cards or handoff notes, they can paste them into a session once the companion is connected. Re-create the useful items as memories with `origin: "user_stated"` only for what the user confirms is accurate, and the rest as `agent_inferred`.

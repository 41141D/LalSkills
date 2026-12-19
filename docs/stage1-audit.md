# LalLite — Stage 1: Repository Audit

**Repository:** `41141D/ai-petApp` (branch `main`, HEAD `9215b54`, 11 commits, 2026-07-01 → 2026-07-10)
**Audited:** 2026-12-19
**Backup:** `ai-petApp-backup-2026-12-19.bundle` — full-history git bundle, verified by re-cloning (11 commits, working tree identical). Restore with `git clone ai-petApp-backup-2026-12-19.bundle ai-petApp`.

## 1. Inventory

| File | Lines | Contents | Verdict |
|---|---|---|---|
| `aipetApp.py` | 432 | PyQt6 window, QThread workers (Ollama, weather, DDGS search), SQLite class, decorators, animation timers | Split: DB concepts reused, rest discarded |
| `promptbuilder.py` | 126 | One static method building a single prompt string: persona + tool rules + memory + history + file + weather + search | Concepts move to SKILL.md; code discarded |
| `dispatcher.py` | 21 | `if/elif` mapping `action` → worker or DB write | Concept moves to MCP tool registry; code discarded |
| `renderer.py` | 92 | QPainter drawing of the face per mood | Discard (brief §8) |
| `README.md` | 14 | Describes PyQt6 + Ollama `qwen2.5:7b` + OpenWeather | Rewrite |

Not in the repo but imported: `config.py` (`from config import OPENWEATHER_API`) and a module named `Signatureproject` (imported by `dispatcher.py`). The app as committed **does not start** without `config.py`, and weather/search **crash** because `Signatureproject` doesn't exist (the code lives in `aipetApp.py`). No tests, no `requirements.txt`, no `.gitignore`, no license.

Dependencies in use: `PyQt6`, `requests`, `ddgs`, plus a running Ollama server. None of these is needed by the new architecture.

## 2. What carries over

### 2.1 Memory logic → `memory`, `storage`
Existing schema (`Signatureproject.db`, created in the current working directory):

```sql
conversations(message_id INTEGER PK AUTOINCREMENT, user_message TEXT, ai_message TEXT,
              date_added TEXT DEFAULT (datetime('now','localtime')))
LongTermMemory(memory_key TEXT, memory_value TEXT)
```

Worth keeping as ideas:
- **Key/value "explicit remember"** — the user asks, the model picks a key and value. This is the seed of explicit memory acquisition. In LalLite it becomes `create_memory` with `source = user_stated`.
- **Recent-context window** (`get_recent_context`, last N turns). In LalLite the host agent owns the conversation, so this doesn't move into the companion. It's only listed here so nobody re-adds it to the companion by mistake.

Defects that the new `memory` module must not repeat:
1. `LongTermMemory` has **no primary key or UNIQUE constraint**, so `INSERT OR REPLACE` never replaces. Every "remember" adds a row, and old and new values for the same key coexist with no ordering. This is exactly the "contradiction handling" problem from the brief, at small scale.
2. No IDs, timestamps, source, or status on memories. Nothing distinguishes a fact from a guess or tells you when it was learned.
3. `recall()` dumps **every** memory into every prompt. There's no retrieval, so it can't scale.
4. Timestamps are local time stored as text, and history is ordered by `date_added` (one-second resolution) instead of `message_id`, so turns within the same second can come back out of order.
5. The DB path is relative to the working directory, so launching from a different folder silently creates a new, empty database.

**Legacy import (proposal):** a one-off importer that reads `LongTermMemory` rows into `memories` with `source = legacy_import`, `status = active`, the original key preserved in metadata, and duplicate keys resolved to the last-inserted row with earlier rows kept as `superseded`. `conversations` is **not** imported as memories by default (raw chat logs aren't user facts); it could be offered as an opt-in evidence import. Decision needed — see §5.

### 2.2 Prompt-building concepts → SKILL.md workflows
`Prompts.build` shows the context the old app thought mattered, in order: persona, tool rules, memory, conversation, file, weather, search, user turn. In LalLite:
- Persona and tool rules → SKILL.md instructions (when to call `search_memories`, `create_memory`, etc.).
- Memory block → `get_user_profile` + `search_memories`, fetched lazily instead of injected wholesale.
- File content → `get_project_context` / `search_project_files`, scoped to authorized workspaces.
- Weather/search results → left to the host agent's own tools.

The prompt also hard-codes the owner's name, age and university. **Nothing personal may ship in the skill**; the profile has to come from the companion at runtime.

### 2.3 Tool-dispatch concept → `mcp_server`
The `AIReply` dataclass (`reply, action, tool_input, memory_key, memory_value`) plus `Tools.dispatch` is a hand-rolled function-calling protocol for a model without native tool use. MCP replaces it entirely: tool names, JSON-schema inputs and validation come from the SDK. What's worth keeping is the **discipline**: a single typed result object per tool and an explicit list of allowed actions. Defects to avoid:
- Only one tool per turn (`in_tool_followup` forcibly sets the next action to `None`).
- Unknown actions fall through silently (`return None`).
- Tool inputs aren't validated (the city name goes straight into a URL).

### 2.4 Validation and async patterns
- **Validation:** there effectively is none. `.strip()` on user input and `memory_key and memory_value` truthiness are the only checks. Nothing to reuse; `security` and the MCP tool schemas start from scratch.
- **Async:** `QThread` + `pyqtSignal` workers. The MCP Python SDK is asyncio-based, so the reusable idea is only "blocking I/O off the main loop" (→ `asyncio.to_thread` for SQLite and git calls). Known defects:
  - `busy_guard` doesn't guard anything, because the method returns as soon as the worker starts, so overlapping requests are possible.
  - `WebSearch` never emits a signal if DDGS raises, so the UI stays "thinking" forever.
  - `requests` calls have no timeout.
  - `catch_errors` prints and swallows exceptions. The brief's "failure recovery" requirement needs errors surfaced and logged, not hidden.

## 3. What gets discarded (brief §8)

| Item | Where | Reason |
|---|---|---|
| Pet rendering and animation | `renderer.py`; timers, `paintEvent`, mood states in `aipetApp.py` | Pet UI is out of scope |
| Desktop UI | `QMainWindow`, widgets, stylesheet, typing effect, file dialog | No mandatory GUI |
| Ollama / Qwen | `ollamastuff`, hard-coded `localhost:11434`, `qwen2.5:7b`, JSON-format prompt | Host agent does reasoning |
| Weather tool | `weatherstuff`, OpenWeather, `config.py` | Not in the brief's requirements; host agents have their own tools |
| DDGS search | `WebSearch`, `ddgs` | Research becomes a skill workflow using the host's search |
| `PyQt6`, `requests`, `ddgs` | all | Unnecessary dependencies |
| Debug decorators `timer`, `log` | `aipetApp.py` | Replaced by stdlib `logging` |

Dropping the weather tool is a product scope change from the old app. It isn't new to the brief, which never lists it, but it's recorded here so the removal is explicit.

## 4. Other findings

- **File reading:** `open(..., "r")` without `encoding=` uses cp1252 on Windows and fails on UTF-8 files. Once uploaded, file contents stay in every prompt until restart. The `observer`/`indexer` must decode explicitly and scope content per request.
- **Search results:** if search returns no results, the worker emits the string `"No results found"`; `Prompts.build` then iterates over its characters and crashes on `.title`.
- **Weather:** the worker ignores `OPENWEATHER_API` and uses a placeholder string, so weather never works even with `config.py` present.
- **Secrets:** none are committed (good), but there's no `.gitignore` protecting `config.py` or `*.db`.

## 5. Decisions needed before the architecture spec

1. **Change detection:** `watchdog` dependency, or polling only (stdlib)?
2. **Destructive-operation confirmation:** soft-delete + CLI purge, a two-step token, MCP elicitation where the host supports it, or a combination?
3. **Workspace authorization:** grant only via CLI (agent can only request)? Recommended.
4. **Legacy import:** import `LongTermMemory` (recommended), and `conversations` as opt-in evidence or not at all?
5. **Restructuring approach:** new repo/branch for LalLite with this repo archived, or rewrite in place? History is preserved either way by the bundle.
6. **Agensi:** what packaging target this refers to.
7. **Minimum Python:** 3.10 (MCP SDK floor) or higher?

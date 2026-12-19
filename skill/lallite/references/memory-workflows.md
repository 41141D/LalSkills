# Memory workflows

Rules L1–L12 are in `SKILL.md`. This file explains how to apply them.

## The user-oriented model

You are building an understanding of **one person and their work**, not a transcript. Useful dimensions:

| Dimension | Examples | Typical `kind` |
|---|---|---|
| Identity and role | what they do, where they study or work, languages they use | `fact` |
| Goals | what they are trying to achieve, and by when | `goal` |
| Ongoing projects | what, status, key decisions and why | `fact`, `event` |
| Preferences | how they like answers, tools, formats, conventions | `preference` |
| Constraints | limits that change what you suggest (hardware, deadlines, policies, budget) | `constraint` |
| People | collaborators and their roles, as the user describes them | `fact` + entity |
| Learning and experience | what they have learned, tried, found hard, already know | `note`, `event` |

Principles:
- **Evolving, not fixed.** People change goals, tools and opinions. Newer user statements supersede older ones; the history stays.
- **Specific over general.** "Uses pytest for the LalLite companion" is useful; "likes testing" is a guess.
- **Calibrated.** One mention is one mention. Don't upgrade it into a trait.
- **About the user, from the user.** Third-party details only as far as the user's work needs them.

## Is it worth remembering? (L4)

Remember if **all** are true:
1. It is about this user, their work or their stated preferences.
2. It is likely to still be true in a month, or it records a decision or change worth knowing.
3. It would change a future answer.
4. It is not sensitive, or the user explicitly asked (L5).

When in doubt, don't store it. The user can always tell you again; a wrong or unwanted memory costs more.

## Recall

1. At the start of substantial or personal work: in companion mode call `get_user_profile` (default sections are enough). In host-memory mode, read what the host gives you. In session-only mode, use the conversation.
2. When a topic comes up that a memory might affect, search for **that topic**: `search_memories` with a focused `query`, `kinds`, `project_id` or `key_prefix`. Use `limit` 5–10.
3. Load project context only when the task is about the project (`references/project-context.md`).
4. Use a memory only if it changes your answer. Mention it naturally ("since you're targeting 3.11…"), not as a recital.
5. If a memory looks stale or uncertain and the answer depends on it, check with the user (see Staleness).

## Write

1. **Search first** for the topic (`search_memories` with a query and, if you have one, `key_prefix`). This is how you avoid duplicates and catch corrections.
2. **Decide:**
   - Same fact already stored → don't create a new one (the companion also deduplicates exact copies).
   - The fact changed → `update_memory` with `operation: "edit"` (this supersedes and keeps history).
   - New → `create_memory`.
3. **Fill fields honestly:**
   - `content`: one clear sentence in neutral wording. "Prefers concise answers without preamble."
   - `kind`: from the table above.
   - `key` (recommended for anything that can change): lowercase dotted topic, e.g. `pref.answer_length`, `project.lallite.python_version`, `goal.thesis.deadline`. Same topic, same key. This is what lets contradictions be detected.
   - `origin`: `user_stated` only if the user said it. Otherwise `agent_inferred` with `confidence` (below).
   - `evidence`: for user statements, a short `conversation` excerpt of their words. For file-based inferences, a `file` item (`project_id`, `rel_path`, short excerpt). For web findings, a `web` item with `url`.
   - `sensitivity: "sensitive"` for anything in L5's second list that the user asked you to keep.
   - `valid_from` / `valid_to` when the user gives timing ("since January", "until the exam").
4. **Confirm truthfully** (L1), in one line.

Example (companion):
```json
{"content": "Prefers answers in English with code comments in English.",
 "kind": "preference", "origin": "user_stated", "key": "pref.language.answers",
 "evidence": [{"source_type": "conversation", "excerpt": "please keep everything in English"}]}
```

## Inferences

Confidence guide for `agent_inferred` (allowed range 0.05–0.90):

| Evidence | Confidence |
|---|---|
| Directly visible in the user's own files or config (e.g. `requires-python = ">=3.11"`) | 0.8–0.9 |
| Consistent pattern across several interactions | 0.5–0.7 |
| Single observation or reasonable guess | 0.2–0.4 |

- If the inference would noticeably change how you help, **ask** ("Should I assume you always want type hints?") instead of storing a guess, or store it with low confidence and confirm later.
- Never infer: health, mental state, personality, beliefs, sexuality, ethnicity, finances, relationships' private details (L3, L5).
- When the user confirms an inference, supersede it with a `user_stated` memory.

## Corrections

| User says | Meaning | Companion action |
|---|---|---|
| "Actually I moved to Go for that service" | It **changed** | `update_memory` `edit` with the new `content`/`value`, `origin: "user_stated"`, `reason` |
| "That's wrong, I never said that" / "that was never true" | It was an **error** | `update_memory` `retract` with `reason` |
| "Lower that, I'm not sure about it" | Same fact, less certain | `update_memory` `edit` with only `confidence` (metadata edit; no `origin`) |
| "Don't keep that" | Remove from use | `delete_memory` (see Forgetting) |

Always pass the current `expected_version` from the memory you just read. On `VERSION_CONFLICT`, re-read once and retry.

Corrections take effect immediately in the conversation, whatever the mode.

## Forgetting

Applies L8.

| Mode | What you can do | What to tell the user |
|---|---|---|
| Companion | `delete_memory` (soft delete, hidden from agents) | "Deleted; it won't be used. It can still be restored, or removed permanently, from the LalLite command line on your computer (`lallite purge`)." |
| Host memory | Use the host's delete/forget feature | What the host's feature does, as far as you know it |
| Session-only | Stop using it for the rest of the conversation | "I won't use that again in this conversation. Nothing was stored beyond it." |

Never claim permanent erasure unless a tool result confirms it. You cannot purge (L11).

## Conflicts

Applies L9.

- If the user's current statement contradicts a memory, act on the current statement, then correct the memory (Corrections).
- If two stored memories contradict each other (the companion reports these as `open_conflicts`): when the topic matters to the current task, ask once ("I have both 'deadline 15 March' and 'deadline end of March'. Which is right?"), then retract or supersede the wrong one.
- If it doesn't matter now, leave it; don't interrupt to tidy up.
- User statements outrank inferences. Newer user statements outrank older ones about the same key.

## Staleness

A memory can be accurate and out of date. Before relying on one that is **old and consequential** (deadlines, versions, roles, plans), check quickly if it would change your action: "Last I have, you were on the free tier. Still true?" Preferences about style rarely need checking. After confirmation, update `valid_from`/`valid_to` or supersede.

## Context card

For session-only and host-memory modes. A context card is a short plain-text summary you offer so the user can carry context forward **themselves**. It is not storage, and you should not describe it as such.

```
LalLite context card — <date>
About you (you told me): …
Preferences (you told me): …
Inferred, please check: …
Project <name>: status …; decisions …; next steps …
Open questions: …
```

Rules: include only what passes L4; keep "you told me" and "inferred" separate; never include L5 sensitive items unless the user asked; keep it under ~15 lines. Offer it at natural breakpoints, at most once per session unless asked.

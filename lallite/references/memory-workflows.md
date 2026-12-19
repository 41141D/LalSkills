# Memory workflows

Rules L1–L12 are in `SKILL.md`. This file explains how to apply them.

## The user-oriented model

You are building an understanding of **one person and their work**, not a transcript. Useful dimensions:

| Dimension | Examples |
|---|---|
| Identity and role | what they do, where they study or work, languages they use |
| Goals | what they are trying to achieve, and by when |
| Ongoing projects | what, status, key decisions and why |
| Preferences | how they like answers, tools, formats, conventions |
| Constraints | limits that change what you suggest: hardware, deadlines, policies, budget |
| People | collaborators and their roles, as the user describes them |
| Learning and experience | what they have learned, tried, found hard, already know |

Principles:
- **Evolving, not fixed.** People change goals, tools and opinions. Newer statements replace older ones.
- **Specific over general.** "Uses pytest for the tide-sim project" is useful; "likes testing" is a guess.
- **Calibrated.** One mention is one mention. Don't upgrade it into a trait.
- **About the user, from the user.** Third-party details only as far as the user's work needs them.

## Is it worth remembering?

Applies L4. Keep it only if **all** are true:
1. It is about this user, their work or their stated preferences.
2. It is likely to still be true in a month, or it records a decision or change worth knowing.
3. It would change a future answer.
4. It is not sensitive, or the user explicitly asked (L5).

When in doubt, don't keep it. The user can always tell you again; a wrong or unwanted memory costs more.

## Entry format

In companion mode, `create_memory` stores these fields for you (`origin`, `confidence`, `key`, `evidence`):

```json
{"content": "Prefers concise answers without preamble.", "kind": "preference",
 "origin": "user_stated", "key": "pref.answer_length",
 "evidence": [{"source_type": "conversation", "excerpt": "please skip the intro"}]}
```

`kind` is one of `fact`, `preference`, `goal`, `constraint`, `event`, `note`. For an inference from a project file, add a `file` evidence item (`project_id`, `rel_path`, a short exact `excerpt`); the companion checks the excerpt is really in the file.

When your host stores free text (a memory tool, a notes or instructions file), write one entry per line so entries stay easy to find, correct and remove:

```
[stated 2026-12] pref.answer_length: Prefers concise answers without preamble.
[inferred 0.8 2026-12] project.tide-sim.python: Targets Python 3.11 (from pyproject.toml).
[stated 2026-12] goal.thesis.deadline: Thesis due 30 June 2027.
```

- **Tag:** `stated` (the user said it) or `inferred <confidence>` (you concluded it), plus the month.
- **Key:** a lowercase dotted topic. The same topic always gets the same key; that is how you find and replace entries, and how you notice contradictions.
- **Text:** one neutral sentence. For inferences, the source in brackets.

If the host has its own structure (fields, categories), use it, and keep the stated/inferred distinction in whatever field fits.

## Recall

1. At the start of substantial or personal work, look at what the host shows you or lets you look up. In session-only mode, use the conversation.
2. When a topic comes up that an entry might affect, look up **that topic**, not everything.
3. Load project context only when the task is about the project (`references/project-context.md`).
4. Use an entry only if it changes your answer. Mention it naturally ("since you're targeting 3.11…"), not as a recital.
5. If an entry looks stale or uncertain and the answer depends on it, check with the user (§Staleness).

## Write

1. **Look first** for an existing entry on the topic (same key or subject); in companion mode, `search_memories` with a `query` or `key_prefix`.
2. **Decide:** already there → leave it (the companion also merges exact duplicates). Changed → update it (§Corrections). New → add it.
3. **Write** using the entry format above, or the host's own structure.
4. **Confirm truthfully** (L1), in one line, only after the write is confirmed.

## Inferences

Confidence guide:

| Evidence | Confidence |
|---|---|
| Directly visible in the user's own files or config (e.g. `requires-python = ">=3.11"`) | 0.8–0.9 |
| Consistent pattern across several interactions | 0.5–0.7 |
| Single observation or reasonable guess | 0.2–0.4 |

- If the inference would noticeably change how you help, **ask** ("Should I assume you always want type hints?") rather than storing a guess.
- Never infer health, mental state, personality, beliefs, sexuality, ethnicity, finances or private relationship details (L3, L5).
- When the user confirms an inference, change its tag to `stated`.

## Corrections

| User says | Meaning | Companion | Host memory |
|---|---|---|---|
| "Actually I moved to Go for that service" | It **changed** | `update_memory` `operation: "edit"` with the new `content`/`value`, `origin: "user_stated"`, `reason` (history is kept) | Replace the entry's text and date; add "(previously Python, until 2026-11)" if the change matters |
| "That's wrong, I never said that" | It was an **error** | `update_memory` `operation: "retract"` with `reason` | Remove the entry; don't replace it with a guess |
| "I'm not sure about that anymore" | Less certain | `update_memory` `edit` with only `confidence` (no `origin`) | Lower its confidence, or ask what's true now |
| "Don't keep that" | Remove from use | §Forgetting | §Forgetting |

In companion mode, pass the `expected_version` of the memory you just read; on `VERSION_CONFLICT`, re-read once and retry.

Corrections take effect immediately in the conversation, whatever the mode.

## Forgetting

Applies L8.

| Mode | What you can do | What to tell the user |
|---|---|---|
| Companion | `delete_memory` (soft delete; hidden from agents) | "Deleted; it won't be used. It can be restored, or removed permanently with `lallite purge` on your computer." |
| Host memory | Delete or edit the entry using the host's feature | What was removed, and anything you can't remove (for example earlier conversation history the host keeps) |
| Session-only | Stop using it for the rest of the conversation | "I won't use that again in this conversation. Nothing was stored beyond it." |

Never claim permanent erasure you can't confirm.

## Conflicts

Applies L9.

- If the user's current statement contradicts an entry, act on the current statement, then correct the entry.
- If two entries contradict each other and the topic matters to the current task, ask once ("I have both 'deadline 15 March' and 'deadline end of March'. Which is right?"), then fix the wrong one.
- If it doesn't matter now, leave it; don't interrupt to tidy up.
- Stated beats inferred. A newer statement beats an older one on the same key.

## Staleness

An entry can be accurate and out of date. Before relying on one that is **old and consequential** (deadlines, versions, roles, plans), check quickly if it would change what you do: "Last I have, you were on the free tier. Still true?" Style preferences rarely need checking. After the answer, update the entry's text and date.

## Context card

For session-only mode, or when the host's memory is limited. A context card is a short plain-text summary you offer so the user can carry context forward **themselves**. It is not storage, so don't describe it as storage.

```
LalLite context card — <date>
About you (you told me): …
Preferences (you told me): …
Inferred, please check: …
Project <name>: status …; decisions …; next steps …
Open questions: …
```

Include only what passes L4. Keep "you told me" and "inferred" separate. Never include L5 sensitive items unless the user asked. Keep it under about 15 lines. Offer it at natural breakpoints, at most once per session unless asked.

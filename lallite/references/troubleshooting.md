# Troubleshooting

## The LalLite tools don't appear

- Treat the session as standalone (Step 0). Don't pretend to save.
- Likely causes, for the user to check: the companion isn't installed; the host's MCP configuration has no `lallite` entry; the session wasn't restarted after configuration; `lallite mcp` fails to start. The user can run `lallite --version` and `lallite doctor` in a terminal.
- If tools appear but every call fails to connect, the server probably stopped. Continue in session-only mode and tell the user once.

## Companion error codes

| Code | What it means | What you do |
|---|---|---|
| `INVALID_INPUT` | A field is missing or wrong (`details.field`) | Fix that field and retry once. If `details.candidates` lists entities, ask the user which one they mean. If `details.reason` is `looks_like_secret`, don't retry or rephrase: credentials are never stored (L5). |
| `NOT_FOUND` | The ID doesn't exist or was purged | Search again; don't recreate deleted information unless the user asks. |
| `INVALID_STATE` | Not allowed in the record's current state (e.g. retracting a superseded memory) | Re-read it and act on the current version. |
| `VERSION_CONFLICT` | Someone else changed the memory | Re-read, re-decide, retry once. |
| `PERMISSION_DENIED` | Agents can't do this | Tell the user which local command does it; don't look for a workaround (L11). |
| `WORKSPACE_NOT_AUTHORIZED` | No access, or only metadata access (`details.required_scope`) | Explain what access would help; request it at most once (`references/project-context.md`). |
| `AUTHORIZATION_PENDING` | A request is waiting for the user | Remind the user of the `lallite workspace grant` command they can run; don't re-request. |
| `AUTHORIZATION_CHANGED` | Access changed while you were saving file evidence; nothing was saved | Retry once; if it fails, report it. |
| `EVIDENCE_MISMATCH` | Your excerpt isn't in the file | Re-read the file and quote exactly, or drop the excerpt. |
| `EVIDENCE_STALE` | The file changed since you read it | Re-read and retry. |
| `RATE_LIMITED` | Too many writes or exports (`details.retry_after_s`) | Stop writing. Keep only what matters; tell the user if something wasn't saved. Never loop. |
| `OBSERVER_NOT_RUNNING` / `OBSERVER_NOT_INSTALLED` | The observer is off or absent | Work from stored data; the user can start it if they want. |
| `STORAGE_BUSY` | Database briefly locked | Retry once after a few seconds. |
| `STORAGE_ERROR`, `SCHEMA_TOO_NEW`, `SCHEMA_TAMPERED`, `INTERNAL` | The companion has a problem | Stop writing for this session; tell the user and suggest `lallite doctor`. |
| `LIMIT_EXCEEDED` | Input or result too large | Narrow the query or shorten the content. |

## The user says "you forgot" or "that's wrong"

1. Check the actual source (profile, `search_memories`, the conversation) rather than defending your answer.
2. If memory is missing: it may never have been saved (look for a confirmation in the conversation), or you are in session-only mode; explain which.
3. If memory is wrong: correct it (`references/memory-workflows.md` §Corrections).

## Repeated conflicts on the same topic

Use a stable `key` for the topic so later statements supersede earlier ones instead of piling up. Ask the user once which version is current, then retract the wrong one.

## Guided install failed

Tell the user which step failed and its error output, and stop. Common causes: Python older than 3.11; no permission to create the venv folder (choose another data folder); `pip` blocked by the network (the wheel is local, but its dependencies come from PyPI).

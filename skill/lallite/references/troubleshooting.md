# Troubleshooting

## The LalLite tools don't appear

- Treat the session as standalone (Step 0). Don't pretend to save.
- Likely causes, for the user to check: the companion isn't installed; the host's MCP configuration doesn't include `lallite`; the agent wasn't restarted after configuration; `lallite mcp` fails to start (they can run `lallite --version` and `lallite doctor` in a terminal).
- If tools appear but every call fails to connect, the server probably crashed. Continue in session-only mode and tell the user once.

## Companion error codes

| Code | What it means | What you do |
|---|---|---|
| `INVALID_INPUT` | A field is missing or wrong (`details.field`) | Fix that field and retry once. If the companion lists `candidates` for an entity, ask the user which one they mean. |
| `NOT_FOUND` | The ID doesn't exist or was purged | Search again; don't recreate deleted information without the user asking. |
| `INVALID_STATE` | Operation not allowed in the record's current state (e.g. retracting a superseded memory) | Re-read it and act on the current version. |
| `VERSION_CONFLICT` | Someone else changed the memory | Re-read, re-decide, retry once. |
| `PERMISSION_DENIED` | Agents can't do this | Tell the user which local command does it; don't look for a workaround (L11). |
| `WORKSPACE_NOT_AUTHORIZED` | No access, or only metadata access (`details.required_scope`) | Explain what access would help; request it at most once (`references/project-context.md`). |
| `AUTHORIZATION_PENDING` | A request is waiting for the user | Remind the user of the `lallite workspace grant` command they can run; don't re-request. |
| `AUTHORIZATION_CHANGED` | Access changed while you were saving file evidence; nothing was saved | Re-run the operation once; if it fails, report it. |
| `EVIDENCE_MISMATCH` | Your excerpt isn't in the file | Re-read the file and quote exactly, or drop the excerpt. |
| `EVIDENCE_STALE` | The file changed since you read it | Re-read and retry. |
| `RATE_LIMITED` | Too many writes or exports (`details.retry_after_s`) | Stop writing. Batch what matters; tell the user if something wasn't saved. Never loop. |
| `OBSERVER_NOT_RUNNING` / `OBSERVER_NOT_INSTALLED` | The observer is off or absent | Work from stored data; the user can start it with `lallite observer start` if they want. |
| `STORAGE_BUSY` | Database briefly locked | Retry once after a few seconds. |
| `STORAGE_ERROR`, `SCHEMA_TOO_NEW`, `SCHEMA_TAMPERED`, `INTERNAL` | The companion has a problem | Stop using it for writes this session; tell the user and suggest `lallite doctor`. |
| `LIMIT_EXCEEDED` | Input or result too large | Narrow the query or shorten the content. |

## The user says "you forgot" or "that's wrong"

1. Check the actual source (profile, `search_memories`, the conversation) rather than defending your answer.
2. If memory was missing: in companion mode, it may never have been saved (look for a confirmation in the conversation); in session-only mode, nothing persists, so explain that.
3. If memory was wrong: correct it (`references/memory-workflows.md` §Corrections).

## Repeated conflicts on the same topic

Use a stable `key` for the topic so later statements supersede earlier ones instead of piling up. Ask the user once which version is current, then retract the wrong one.

## The user wants something removed for good

In companion mode `delete_memory` hides it. Permanent removal happens on the user's computer: `lallite purge memory <id>` (the CLI asks for confirmation). Tell the user; never run it yourself (L11).

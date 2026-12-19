# LalLite companion

Optional local companion for the LalLite skill: a SQLite memory store, the `lallite` command line, an MCP server (`lallite mcp`) and an optional file observer. Everything stays on your computer; no account or cloud service.

```
pip install lallite-0.1.0-py3-none-any.whl            # or: pipx install ...
pip install "lallite[observer] @ file:lallite-0.1.0-py3-none-any.whl"   # with the observer
lallite init
claude mcp add lallite -- lallite mcp                 # or your agent's MCP configuration
```

See the repository README for the full command list.

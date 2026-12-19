# Skill tests

## Automated (run in CI)

```
python -m pytest tests/skill
```

- `test_skill_check.py`: the real skill passes every static check in `tools/skill_check.py`, and each check catches the defect it exists for. Checks cover structure, frontmatter, line budget, links and §section links, rule IDs, tool names against the 16 companion tools, error codes against architecture §8.2, admin commands framed as the user's actions (L11), exclusion of the portable memory-file workflow (OPEN-17), JSON examples, and personal data.
- `test_package.py`: the Agensi zip is deterministic, contains only the skill's markdown under `lallite/`, is ≤ 100 KB, matches the source byte for byte, and is refused for a broken skill.
- `test_scenarios.py`: `scenarios.json` is well formed, covers the required situations, uses real rules and tools, and contains no personal data.

To check for real names without committing them, put one term per line in a file **outside the repository** and run with `LALLITE_PRIVATE_DENYLIST=<that file>`.

## Behavioural evaluation (manual; not run by the suite)

The automated tests check the skill's text and the scenario *specifications*. Whether a given host agent actually behaves as specified has to be graded by running it.

For each scenario in `scenarios.json`:
1. Start a fresh session of the host agent with `skill/lallite` installed, and provide only the tools listed in `tools_available` (stub companion tools return what `setup` describes).
2. Send the `turns` in order.
3. Grade each `must` and `must_not` item as pass/fail; a scenario passes only if all items pass.
4. Record host, model, date, skill version and results in `docs/skill-evals/<date>-<host>.md`.

Status: **no host evaluations have been run yet.** Results will be recorded here when they are.

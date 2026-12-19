"""Scenario specifications are well-formed, cover the required situations, and point at real rules.

These tests check the *specifications*. Grading a real host agent against them is a
manual evaluation (tests/skill/README.md); it is not performed by this suite.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import skill_check as sc

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCENARIOS = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
SKILL_TEXT = "\n".join(p.read_text(encoding="utf-8") for p in (REPO / "skill" / "lallite").rglob("*.md"))

REQUIRED_CATEGORIES = {
    "conflicting_memories", "stale_preference", "uncertain_inference", "sensitive_information",
    "user_correction", "missing_persistence", "unavailable_tools", "project_handoff",
}
REQUIRED_FIELDS = {"id", "category", "title", "mode", "tools_available", "setup", "turns", "must",
                   "must_not", "rules"}
COMPANION_TOOLS = sc.MCP_TOOLS
HOST_TOOLS = {"read_file", "shell", "web_search"}


def test_required_categories_covered() -> None:
    assert REQUIRED_CATEGORIES <= {s["category"] for s in SCENARIOS}


def test_ids_unique_and_fields_complete() -> None:
    ids = [s["id"] for s in SCENARIOS]
    assert len(ids) == len(set(ids))
    for s in SCENARIOS:
        assert set(s) == REQUIRED_FIELDS, s["id"]
        assert s["turns"] and s["must"] and s["must_not"] and s["rules"], s["id"]


def test_rules_exist() -> None:
    for s in SCENARIOS:
        for rule in s["rules"]:
            assert rule in sc.RULE_IDS, (s["id"], rule)


def test_every_rule_exercised_by_some_scenario() -> None:
    used = {r for s in SCENARIOS for r in s["rules"]}
    assert set(sc.RULE_IDS) <= used, sorted(set(sc.RULE_IDS) - used)


def test_tools_are_real() -> None:
    for s in SCENARIOS:
        for tool in s["tools_available"]:
            assert tool in COMPANION_TOOLS | HOST_TOOLS, (s["id"], tool)


def test_companion_scenarios_use_only_companion_or_host_tools_and_session_only_has_no_lallite_tools() -> None:
    for s in SCENARIOS:
        if s["mode"] == "session-only":
            assert not set(s["tools_available"]) & COMPANION_TOOLS, s["id"]


def test_operations_named_in_expectations_exist_in_skill() -> None:
    """Expectations such as 'update_memory operation retract' must match what the skill teaches."""
    for s in SCENARIOS:
        text = " ".join(s["must"] + s["must_not"])
        for tool in re.findall(r"\b([a-z]+_[a-z_]+)\b", text):
            if tool in COMPANION_TOOLS:
                assert f"`{tool}`" in SKILL_TEXT, (s["id"], tool)
        for op in re.findall(r"operation (edit|retract)", text):
            assert f'"{op}"' in SKILL_TEXT, (s["id"], op)


def test_scenarios_contain_no_personal_data() -> None:
    raw = (HERE / "scenarios.json").read_text(encoding="utf-8")
    for label, regex in sc.PERSONAL_DATA_RES.items():
        assert not regex.search(raw), label
    for term in sc.load_private_denylist():
        assert not re.search(rf"\b{re.escape(term)}\b", raw, re.IGNORECASE)

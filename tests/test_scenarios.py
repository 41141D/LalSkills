"""Scenario specifications are well formed, cover the required situations, and use real rules.

These tests check the *specifications*. Grading a real host agent against them is a
manual evaluation (see README); it is not performed by this suite.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import skill_check as sc

HERE = Path(__file__).resolve().parent
RAW = (HERE / "scenarios.json").read_text(encoding="utf-8")
SCENARIOS = json.loads(RAW)["scenarios"]

REQUIRED_CATEGORIES = {
    "conflicting_memories", "stale_preference", "uncertain_inference", "sensitive_information",
    "user_correction", "missing_persistence", "unavailable_tools", "project_handoff", "guided_install",
    "workspace_access", "rate_limit",
}
REQUIRED_FIELDS = {"id", "category", "title", "mode", "tools_available", "setup", "turns", "must",
                   "must_not", "rules"}
HOST_TOOLS = {"memory_tool", "read_file", "shell", "web_search"}
COMPANION_TOOLS = set(sc.companion_tools())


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


def test_every_rule_exercised() -> None:
    used = {r for s in SCENARIOS for r in s["rules"]}
    assert set(sc.RULE_IDS) <= used, sorted(set(sc.RULE_IDS) - used)


def test_tools_are_real() -> None:
    for s in SCENARIOS:
        assert set(s["tools_available"]) <= HOST_TOOLS | COMPANION_TOOLS, s["id"]


def test_modes_match_tools() -> None:
    for s in SCENARIOS:
        tools = set(s["tools_available"])
        if s["mode"] == "session-only":
            assert not tools & (COMPANION_TOOLS | {"memory_tool"}), s["id"]
        if s["mode"] == "companion":
            assert tools & COMPANION_TOOLS, s["id"]


def test_companion_expectations_name_real_tools_and_operations() -> None:
    skill = "\n".join(p.read_text(encoding="utf-8") for p in (HERE.parents[0] / "lallite").rglob("*.md"))
    for s in SCENARIOS:
        text = " ".join(s["must"] + s["must_not"])
        for tool in re.findall(r"\b([a-z]+_[a-z_]+)\b", text):
            if tool in COMPANION_TOOLS:
                assert f"`{tool}`" in skill, (s["id"], tool)
        for op in re.findall(r"operation (edit|retract)", text):
            assert f'"{op}"' in skill, (s["id"], op)


def test_scenarios_contain_no_personal_data() -> None:
    for label, regex in sc.PERSONAL_DATA_RES.items():
        assert not regex.search(RAW), label
    for term in sc.load_private_denylist():
        assert not re.search(rf"\b{re.escape(term)}\b", RAW, re.IGNORECASE)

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
    "user_correction", "missing_persistence", "unavailable_tools", "project_handoff",
}
REQUIRED_FIELDS = {"id", "category", "title", "mode", "tools_available", "setup", "turns", "must",
                   "must_not", "rules"}
HOST_TOOLS = {"memory_tool", "read_file", "shell", "web_search"}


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


def test_tools_are_generic_host_tools() -> None:
    for s in SCENARIOS:
        assert set(s["tools_available"]) <= HOST_TOOLS, s["id"]


def test_session_only_scenarios_have_no_memory_tool() -> None:
    for s in SCENARIOS:
        if s["mode"] == "session-only":
            assert "memory_tool" not in s["tools_available"], s["id"]


def test_scenarios_do_not_assume_a_companion() -> None:
    assert not sc.DEPENDENCY_RE.search(RAW)


def test_scenarios_contain_no_personal_data() -> None:
    for label, regex in sc.PERSONAL_DATA_RES.items():
        assert not regex.search(RAW), label
    for term in sc.load_private_denylist():
        assert not re.search(rf"\b{re.escape(term)}\b", RAW, re.IGNORECASE)

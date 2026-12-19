"""The real skill passes every check, and each check catches the defect it exists for."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

import skill_check as sc

REPO = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO / "skill" / "lallite"
SPEC = REPO / "docs" / "LALLITE_ARCHITECTURE_v1.md"


@pytest.fixture()
def skill_copy(tmp_path: Path) -> Path:
    dest = tmp_path / "lallite"
    shutil.copytree(SKILL_DIR, dest)
    return dest


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"fixture text not found: {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_real_skill_passes_all_checks() -> None:
    assert sc.check_skill(SKILL_DIR, SPEC) == []


def test_spec_is_present_so_error_code_check_runs() -> None:
    assert SPEC.exists()
    assert "AUTHORIZATION_CHANGED" in sc.spec_error_codes(SPEC.read_text(encoding="utf-8"))


def test_skill_md_within_line_budget() -> None:
    lines = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").count("\n") + 1
    assert lines <= sc.MAX_SKILL_MD_LINES


def test_all_sixteen_tools_documented_in_skill_md() -> None:
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    for tool in sc.MCP_TOOLS:
        assert f"`{tool}`" in text, tool


# --- negative cases: each check must fire -------------------------------------------------

def test_detects_missing_reference(skill_copy: Path) -> None:
    (skill_copy / "references" / "privacy.md").unlink()
    assert any("missing file: references/privacy.md" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_unexpected_file(skill_copy: Path) -> None:
    (skill_copy / "helper.py").write_text("print('x')\n", encoding="utf-8")
    assert any("unexpected file" in p for p in sc.check_skill(skill_copy, SPEC))


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_detects_executable(skill_copy: Path) -> None:
    (skill_copy / "references" / "privacy.md").chmod(0o755)
    assert any("executable file" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_bad_frontmatter_name(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "name: lallite", "name: other")
    assert any("name must be" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_extra_frontmatter_key(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "name: lallite\n", "name: lallite\nversion: 1\n")
    assert any("frontmatter keys" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_too_many_lines(skill_copy: Path) -> None:
    path = skill_copy / "SKILL.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n" * 400, encoding="utf-8")
    assert any("lines (max" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_broken_section_link(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "§Corrections", "§Nonexistent")
    assert any("§Nonexistent not found" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_undefined_rule(skill_copy: Path) -> None:
    edit(skill_copy / "references" / "privacy.md", "(L10)", "(L42)")
    assert any("undefined rule L42" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_unknown_tool(skill_copy: Path) -> None:
    edit(skill_copy / "references" / "troubleshooting.md", "Search again", "Call `restore_memory` or search again")
    assert any("restore_memory" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_missing_error_code(skill_copy: Path) -> None:
    edit(skill_copy / "references" / "troubleshooting.md", "| `LIMIT_EXCEEDED` |", "| `TOO_BIG` |")
    problems = sc.check_skill(skill_copy, SPEC)
    assert any("lacks error codes" in p and "LIMIT_EXCEEDED" in p for p in problems)
    assert any("not defined by the architecture" in p and "TOO_BIG" in p for p in problems)


def test_detects_admin_command_given_to_agent(skill_copy: Path) -> None:
    path = skill_copy / "references" / "memory-workflows.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nThen run `lallite purge memory <id>` to finish.\n",
                    encoding="utf-8")
    assert any("admin command not framed" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_memory_file_workflow(skill_copy: Path) -> None:
    path = skill_copy / "references" / "memory-workflows.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nWrite events to lallite-memory.agent.jsonl.\n",
                    encoding="utf-8")
    assert any("OPEN-17" in p for p in sc.check_skill(skill_copy, SPEC))


def test_detects_invalid_json_example(skill_copy: Path) -> None:
    path = skill_copy / "references" / "research-workflow.md"
    path.write_text(path.read_text(encoding="utf-8") + '\n```json\n{"a": }\n```\n', encoding="utf-8")
    assert any("invalid JSON example" in p for p in sc.check_skill(skill_copy, SPEC))


@pytest.mark.parametrize("snippet,label", [
    ("contact: someone@example.com", "email address"),
    ("stored in /home/alice/notes", "home directory path"),
    ("stored in C:\\Users\\alice\\notes", "home directory path"),
    ("call +964 750 123 4567", "phone number"),
])
def test_detects_personal_data(skill_copy: Path, snippet: str, label: str) -> None:
    path = skill_copy / "references" / "privacy.md"
    path.write_text(path.read_text(encoding="utf-8") + f"\n{snippet}\n", encoding="utf-8")
    assert any(label in p for p in sc.check_skill(skill_copy, SPEC))


def test_private_denylist_is_applied(skill_copy: Path) -> None:
    path = skill_copy / "references" / "privacy.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nExample user: Quillon.\n", encoding="utf-8")
    files = sc.SkillFiles.load(skill_copy)
    assert sc.check_personal_data(files, denylist=["Quillon"])
    assert not sc.check_personal_data(sc.SkillFiles.load(SKILL_DIR), denylist=["Quillon"])


def test_private_denylist_from_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    deny = tmp_path / "deny.txt"
    deny.write_text("# comment\nQuillon\n", encoding="utf-8")
    monkeypatch.setenv("LALLITE_PRIVATE_DENYLIST", str(deny))
    assert sc.load_private_denylist() == ["Quillon"]

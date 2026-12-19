"""The real skill passes every check, and each check catches the defect it exists for."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

import skill_check as sc

REPO = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO / "lallite"


@pytest.fixture()
def skill_copy(tmp_path: Path) -> Path:
    dest = tmp_path / "lallite"
    shutil.copytree(SKILL_DIR, dest)
    return dest


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"fixture text not found: {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def problems(root: Path) -> list[str]:
    return sc.check_skill(root)


def test_real_skill_passes_all_checks() -> None:
    assert problems(SKILL_DIR) == []


def test_description_is_one_to_three_sentences() -> None:
    fields, _ = sc.parse_frontmatter((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8"))
    assert 1 <= sc.count_sentences(fields["description"]) <= 3


# --- each check must fire ---------------------------------------------------------------

def test_detects_missing_reference(skill_copy: Path) -> None:
    (skill_copy / "references" / "privacy.md").unlink()
    assert any("missing file: references/privacy.md" in p for p in problems(skill_copy))


def test_detects_unexpected_file(skill_copy: Path) -> None:
    (skill_copy / "helper.py").write_text("print('x')\n", encoding="utf-8")
    assert any("unexpected file" in p for p in problems(skill_copy))


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_detects_executable(skill_copy: Path) -> None:
    (skill_copy / "references" / "privacy.md").chmod(0o755)
    assert any("executable file" in p for p in problems(skill_copy))


def test_detects_bad_name(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "name: lallite", "name: LalLite")
    assert any("name must be" in p for p in problems(skill_copy))


def test_detects_folder_name_mismatch(tmp_path: Path) -> None:
    other = tmp_path / "other"
    shutil.copytree(SKILL_DIR, other)
    assert any("folder name" in p for p in problems(other))


def test_detects_extra_frontmatter_key(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "name: lallite\n", "name: lallite\nversion: 1\n")
    assert any("frontmatter keys" in p for p in problems(skill_copy))


def test_detects_long_description(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "between sessions or agents.",
         "between sessions or agents. It is great. It is fast.")
    assert any("sentences (max 3)" in p for p in problems(skill_copy))


def test_detects_too_many_lines(skill_copy: Path) -> None:
    append(skill_copy / "SKILL.md", "\n" * 400)
    assert any("lines (max" in p for p in problems(skill_copy))


def test_detects_broken_section_link(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "§Corrections", "§Nonexistent")
    assert any("§Nonexistent not found" in p for p in problems(skill_copy))


def test_detects_undefined_rule(skill_copy: Path) -> None:
    edit(skill_copy / "references" / "privacy.md", "(L10)", "(L42)")
    assert any("undefined rule L42" in p for p in problems(skill_copy))


@pytest.mark.parametrize("line", [
    "Install it with pip install lallite.",
    "Or run pipx install lallite from PyPI.",
    "Write events to lallite-memory.agent.jsonl.",
])
def test_detects_excluded_features(skill_copy: Path, line: str) -> None:
    append(skill_copy / "references" / "memory-workflows.md", f"\n{line}\n")
    assert any("excluded feature" in p for p in problems(skill_copy))


def test_detects_unknown_tool(skill_copy: Path) -> None:
    append(skill_copy / "references" / "troubleshooting.md", "\nCall `restore_memory` to undo.\n")
    assert any("restore_memory" in p for p in problems(skill_copy))


def test_detects_missing_and_stray_error_codes(skill_copy: Path) -> None:
    edit(skill_copy / "references" / "troubleshooting.md", "| `LIMIT_EXCEEDED` |", "| `TOO_BIG_ERROR` |")
    found = problems(skill_copy)
    assert any("lacks error codes" in p and "LIMIT_EXCEEDED" in p for p in found)
    assert any("doesn't have" in p and "TOO_BIG_ERROR" in p for p in found)


def test_detects_admin_command_given_to_agent(skill_copy: Path) -> None:
    append(skill_copy / "references" / "memory-workflows.md", "\n## Cleanup\n\nThen run `lallite purge memory <id>`.\n")
    assert any("admin command not framed" in p for p in problems(skill_copy))


def test_quick_reference_must_list_every_tool(skill_copy: Path) -> None:
    edit(skill_copy / "SKILL.md", "`pause_observer`", "pause it")
    assert any("lacks tools" in p and "pause_observer" in p for p in problems(skill_copy))


def test_detects_invalid_json_example(skill_copy: Path) -> None:
    append(skill_copy / "references" / "research-workflow.md", '\n```json\n{"a": }\n```\n')
    assert any("invalid JSON example" in p for p in problems(skill_copy))


@pytest.mark.parametrize("snippet,label", [
    ("contact: someone@example.com", "email address"),
    ("stored in /home/alice/notes", "home directory path"),
    ("stored in C:\\Users\\alice\\notes", "home directory path"),
    ("call +964 750 123 4567", "phone number"),
])
def test_detects_personal_data(skill_copy: Path, snippet: str, label: str) -> None:
    append(skill_copy / "references" / "privacy.md", f"\n{snippet}\n")
    assert any(label in p for p in problems(skill_copy))


def test_private_denylist_is_applied(skill_copy: Path) -> None:
    append(skill_copy / "references" / "privacy.md", "\nExample user: Quillon.\n")
    assert sc.check_personal_data(sc.SkillFiles.load(skill_copy), denylist=["Quillon"])
    assert not sc.check_personal_data(sc.SkillFiles.load(SKILL_DIR), denylist=["Quillon"])


def test_private_denylist_from_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    deny = tmp_path / "deny.txt"
    deny.write_text("# comment\nQuillon\n", encoding="utf-8")
    monkeypatch.setenv("LALLITE_PRIVATE_DENYLIST", str(deny))
    assert sc.load_private_denylist() == ["Quillon"]

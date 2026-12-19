"""Static validation of the LalLite skill (stdlib only).

Used by ``tools/package_skill.py`` before packaging and by the tests.
Every check returns human-readable problems; an empty list means the skill passes.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

SKILL_NAME = "lallite"
MAX_SKILL_MD_LINES = 300
MAX_DESCRIPTION_SENTENCES = 3            # Agensi format guide: one to three sentences
MAX_DESCRIPTION_CHARS = 1024
RULE_IDS = [f"L{i}" for i in range(1, 13)]
NAME_RE = re.compile(r"^[a-z0-9-]+$")    # lowercase letters, numbers, hyphens

REQUIRED_REFERENCES = [
    "memory-workflows.md",
    "project-context.md",
    "research-workflow.md",
    "privacy.md",
]

# The skill is standalone: it must not depend on, or promise, a companion app,
# an MCP server, a portable memory-file format, or any install.
DEPENDENCY_RE = re.compile(
    r"\bcompanion\b|\bMCP\b|mcp__|get_user_profile|search_memories|create_memory|update_memory|"
    r"delete_memory|lallite-memory\.|pip install|pipx install|lallite (init|mcp|workspace|purge)",
    re.IGNORECASE,
)

# Generic personal-data patterns. Real names are checked via an optional,
# uncommitted deny-list file named by $LALLITE_PRIVATE_DENYLIST.
PERSONAL_DATA_RES = {
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "home directory path": re.compile(r"(/home/[a-z]|/Users/[A-Za-z]|[A-Za-z]:\\Users\\)"),
    "phone number": re.compile(r"\+\d[\d\s-]{8,}\d"),
}

FILE_TOKEN_RE = re.compile(r"(references/[a-z-]+\.md|SKILL\.md)")
SECTION_RE = re.compile(r"§([A-Z][A-Za-z ]*[A-Za-z])")
RULE_DEF_RE = re.compile(r"^\*\*(L\d+)\.", re.MULTILINE)
RULE_USE_RE = re.compile(r"\bL(\d+)\b")


@dataclass
class SkillFiles:
    root: Path
    texts: dict[str, str] = field(default_factory=dict)   # relative posix path -> text

    @classmethod
    def load(cls, root: Path) -> "SkillFiles":
        files = cls(root=root)
        for path in sorted(root.rglob("*")):
            if path.is_file():
                files.texts[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
        return files

    @property
    def skill_md(self) -> str:
        return self.texts.get("SKILL.md", "")


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Return (fields, body) for the simple ``key: value`` frontmatter used by SKILL.md."""
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md must start with a '---' frontmatter line")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError("frontmatter is not closed with '---'")
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"malformed frontmatter line: {line!r}")
        fields[key.strip()] = value.strip()
    return fields, text[end + 5:]


def headings(text: str) -> set[str]:
    return {m.group(1).strip() for m in re.finditer(r"^#{1,6}\s+(.+)$", text, re.MULTILINE)}


def count_sentences(text: str) -> int:
    # Quoted phrases like "remember this" don't end sentences; split on ., !, ? followed by space + capital.
    return len([s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text.strip()) if s])


def check_structure(files: SkillFiles) -> list[str]:
    problems = []
    allowed = {"SKILL.md"} | {f"references/{n}" for n in REQUIRED_REFERENCES}
    problems += [f"unexpected file in skill: {rel}" for rel in files.texts if rel not in allowed]
    problems += [f"missing file: {rel}" for rel in sorted(allowed) if rel not in files.texts]
    if os.name != "nt":
        for path in files.root.rglob("*"):
            if path.is_file() and os.access(path, os.X_OK):
                problems.append(f"executable file: {path.relative_to(files.root).as_posix()}")
    return problems


def check_frontmatter(files: SkillFiles) -> list[str]:
    try:
        fields, _ = parse_frontmatter(files.skill_md)
    except ValueError as exc:
        return [str(exc)]
    problems = []
    if set(fields) != {"name", "description"}:
        problems.append(f"frontmatter keys must be exactly name, description; got {sorted(fields)}")
    name = fields.get("name", "")
    if name != SKILL_NAME or not NAME_RE.match(name):
        problems.append(f"name must be {SKILL_NAME!r} (lowercase, digits, hyphens) and match the folder")
    if files.root.name != name:
        problems.append(f"folder name {files.root.name!r} must match name {name!r}")
    desc = fields.get("description", "")
    if not desc:
        problems.append("description is empty")
    if len(desc) > MAX_DESCRIPTION_CHARS:
        problems.append(f"description is {len(desc)} chars (max {MAX_DESCRIPTION_CHARS})")
    if count_sentences(desc) > MAX_DESCRIPTION_SENTENCES:
        problems.append(f"description has {count_sentences(desc)} sentences (max {MAX_DESCRIPTION_SENTENCES})")
    if "<" in desc or ">" in desc:
        problems.append("description must not contain angle brackets")
    lines = files.skill_md.count("\n") + 1
    if lines > MAX_SKILL_MD_LINES:
        problems.append(f"SKILL.md has {lines} lines (max {MAX_SKILL_MD_LINES})")
    return problems


def check_references(files: SkillFiles) -> list[str]:
    """Every reference is linked from SKILL.md, and every §Section link resolves.

    A ``§Name`` refers to a heading in the nearest file named earlier on the same line;
    with no file named, to the current file.
    """
    problems = [f"SKILL.md never points to references/{n}"
                for n in REQUIRED_REFERENCES if f"references/{n}" not in files.skill_md]
    for rel, text in files.texts.items():
        for line in text.splitlines():
            for m in FILE_TOKEN_RE.finditer(line):
                if m.group(1) not in files.texts:
                    problems.append(f"{rel}: link to missing {m.group(1)}")
            for m in SECTION_RE.finditer(line):
                before = FILE_TOKEN_RE.findall(line[: m.start()])
                target = before[-1] if before else rel
                if target in files.texts and m.group(1) not in headings(files.texts[target]):
                    problems.append(f"{rel}: section §{m.group(1)} not found in {target}")
    return problems


def check_rules(files: SkillFiles) -> list[str]:
    problems = []
    defined = RULE_DEF_RE.findall(files.skill_md)
    if defined != RULE_IDS:
        problems.append(f"rules must be defined once each, in order {RULE_IDS}; got {defined}")
    for rel, text in files.texts.items():
        for m in RULE_USE_RE.finditer(text):
            if f"L{m.group(1)}" not in RULE_IDS:
                problems.append(f"{rel}: reference to undefined rule L{m.group(1)}")
    return problems


def check_standalone(files: SkillFiles) -> list[str]:
    problems = []
    for rel, text in files.texts.items():
        for lineno, line in enumerate(text.splitlines(), 1):
            m = DEPENDENCY_RE.search(line)
            if m:
                problems.append(f"{rel}:{lineno}: refers to a dependency the skill must not need ({m.group(0)!r})")
    return problems


def check_json_examples(files: SkillFiles) -> list[str]:
    problems = []
    for rel, text in files.texts.items():
        for m in re.finditer(r"```json\n(.*?)```", text, re.DOTALL):
            try:
                json.loads(m.group(1))
            except json.JSONDecodeError as exc:
                problems.append(f"{rel}: invalid JSON example ({exc.msg})")
    return problems


def load_private_denylist() -> list[str]:
    path = os.environ.get("LALLITE_PRIVATE_DENYLIST")
    if not path:
        return []
    return [line.strip() for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def check_personal_data(files: SkillFiles, denylist: list[str] | None = None) -> list[str]:
    problems = []
    terms = denylist if denylist is not None else load_private_denylist()
    for rel, text in files.texts.items():
        for label, regex in PERSONAL_DATA_RES.items():
            if regex.search(text):
                problems.append(f"{rel}: contains a {label}")
        for term in terms:
            if re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE):
                problems.append(f"{rel}: contains a deny-listed personal term")
    return problems


CHECKS = (check_structure, check_frontmatter, check_references, check_rules,
          check_standalone, check_json_examples, check_personal_data)


def check_skill(root: Path) -> list[str]:
    files = SkillFiles.load(root)
    problems: list[str] = []
    for check in CHECKS:
        problems.extend(check(files))
    return problems


if __name__ == "__main__":
    import sys
    found = check_skill(Path(__file__).resolve().parents[1] / SKILL_NAME)
    for p in found:
        print(f"FAIL: {p}")
    print("skill check:", "OK" if not found else f"{len(found)} problem(s)")
    sys.exit(1 if found else 0)

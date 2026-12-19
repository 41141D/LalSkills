"""Static validation of the LalLite Agensi skill (stdlib only).

Used by ``tools/package_skill.py`` before packaging and by ``tests/skill``.
Every check returns human-readable problems; an empty list means the skill passes.

The checks enforce architecture v1.3 §14 (skill contents and constraints) and the
cross-references between ``SKILL.md`` and its references, so that the text the
agent reads stays consistent with the companion's real tool surface (§8).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

SKILL_NAME = "lallite"
MAX_SKILL_MD_LINES = 300          # P20
MAX_DESCRIPTION_CHARS = 1024
RULE_IDS = [f"L{i}" for i in range(1, 13)]

REQUIRED_REFERENCES = [
    "memory-workflows.md",
    "project-context.md",
    "research-workflow.md",
    "privacy.md",
    "companion-setup.md",
    "troubleshooting.md",
]

# The 16 MCP tools of architecture v1.3 §8.3 / Appendix B.
MCP_TOOLS = {
    "get_user_profile", "search_memories", "create_memory", "update_memory",
    "delete_memory", "list_projects", "get_project_context", "get_project_history",
    "search_project_files", "get_recent_project_changes", "list_authorized_workspaces",
    "request_workspace_authorization", "get_observer_status", "pause_observer",
    "export_user_model", "import_user_model",
}

# Local administrative commands that only the user may run (L11, D4, D5).
ADMIN_COMMAND_RE = re.compile(
    r"lallite\s+(workspace\s+(grant|deny|revoke)|purge|memory\s+(restore|reinstate)|"
    r"entity\s+(restore|merge|delete)|import\b|backup\s+restore)"
)
USER_FRAMING_RE = re.compile(r"\b(user|users|user's|you|your)\b", re.IGNORECASE)

# Portable memory-file workflow is excluded until OPEN-17 is adopted.
EXCLUDED_FEATURE_RE = re.compile(r"lallite-memory\.|memory-file|memory file format", re.IGNORECASE)

# Generic personal-data patterns. Real names are checked via an optional,
# uncommitted deny-list file named by $LALLITE_PRIVATE_DENYLIST.
PERSONAL_DATA_RES = {
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "home directory path": re.compile(r"(/home/[a-z]|/Users/[A-Za-z]|[A-Za-z]:\\Users\\)"),
    "phone number": re.compile(r"\+\d[\d\s-]{8,}\d"),
}

ENV_VARS = {"LALLITE_HOME"}        # environment variables, not error codes

TOOL_TOKEN_RE = re.compile(r"`([a-z]+(?:_[a-z]+)+)`")
ERROR_CODE_RE = re.compile(r"`([A-Z][A-Z_]{3,})`")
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
                rel = path.relative_to(root).as_posix()
                files.texts[rel] = path.read_text(encoding="utf-8")
        return files

    @property
    def skill_md(self) -> str:
        return self.texts.get("SKILL.md", "")

    def all_text(self) -> str:
        return "\n".join(self.texts.values())


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Return (fields, body). Supports the simple ``key: value`` form used by SKILL.md."""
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


def spec_error_codes(spec_text: str) -> set[str]:
    """Error codes from the §8.2 table of the architecture document."""
    start = spec_text.index("### 8.2 Error codes")
    end = spec_text.index("### 8.3", start)
    codes: set[str] = set()
    for line in spec_text[start:end].splitlines():
        if line.startswith("| `"):
            codes.update(re.findall(r"`([A-Z][A-Z_]+)`", line.split("|")[1]))
    return codes


def check_structure(files: SkillFiles) -> list[str]:
    problems: list[str] = []
    allowed = {"SKILL.md"} | {f"references/{name}" for name in REQUIRED_REFERENCES}
    for rel in files.texts:
        if rel not in allowed:
            problems.append(f"unexpected file in skill: {rel}")
    for rel in allowed:
        if rel not in files.texts:
            problems.append(f"missing file: {rel}")
    for path in files.root.rglob("*"):
        if path.is_file() and os.access(path, os.X_OK) and os.name != "nt":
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
    if fields.get("name") != SKILL_NAME:
        problems.append(f"name must be {SKILL_NAME!r}")
    desc = fields.get("description", "")
    if not desc:
        problems.append("description is empty")
    if len(desc) > MAX_DESCRIPTION_CHARS:
        problems.append(f"description is {len(desc)} chars (max {MAX_DESCRIPTION_CHARS})")
    if "<" in desc or ">" in desc:
        problems.append("description must not contain angle brackets")
    lines = files.skill_md.count("\n") + 1
    if lines > MAX_SKILL_MD_LINES:
        problems.append(f"SKILL.md has {lines} lines (max {MAX_SKILL_MD_LINES})")
    return problems


FILE_TOKEN_RE = re.compile(r"(references/[a-z-]+\.md|SKILL\.md)")
SECTION_RE = re.compile(r"§([A-Z][A-Za-z ]*[A-Za-z])")


def check_references(files: SkillFiles) -> list[str]:
    """Every reference file is linked from SKILL.md, and every §Section link resolves.

    A ``§Name`` refers to a heading in the nearest file named earlier on the same line
    (``references/x.md`` or ``SKILL.md``); with no file named, to the current file.
    """
    problems = []
    for name in REQUIRED_REFERENCES:
        if f"references/{name}" not in files.skill_md:
            problems.append(f"SKILL.md never points to references/{name}")
    for rel, text in files.texts.items():
        for line in text.splitlines():
            for m in FILE_TOKEN_RE.finditer(line):
                if m.group(1) not in files.texts:
                    problems.append(f"{rel}: link to missing {m.group(1)}")
            for m in SECTION_RE.finditer(line):
                before = FILE_TOKEN_RE.findall(line[: m.start()])
                target = before[-1] if before else rel
                if target not in files.texts:
                    continue  # missing file already reported
                if m.group(1) not in headings(files.texts[target]):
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


def check_tools(files: SkillFiles) -> list[str]:
    problems = []
    text = files.all_text()
    mentioned = {t for t in TOOL_TOKEN_RE.findall(text)
                 if t.split("_")[0] in {"get", "search", "create", "update", "delete", "list",
                                        "request", "pause", "export", "import", "resume", "restore",
                                        "purge", "grant"}}
    unknown = mentioned - MCP_TOOLS
    if unknown:
        problems.append(f"tool names not in the companion's surface: {sorted(unknown)}")
    missing = MCP_TOOLS - set(TOOL_TOKEN_RE.findall(files.skill_md))
    if missing:
        problems.append(f"SKILL.md quick reference lacks tools: {sorted(missing)}")
    return problems


def check_error_codes(files: SkillFiles, spec_text: str | None) -> list[str]:
    if spec_text is None:
        return []
    spec = spec_error_codes(spec_text)
    documented = set(ERROR_CODE_RE.findall(files.texts.get("references/troubleshooting.md", "")))
    problems = []
    if spec - documented:
        problems.append(f"troubleshooting.md lacks error codes: {sorted(spec - documented)}")
    used = set(ERROR_CODE_RE.findall(files.all_text())) - ENV_VARS
    stray = {c for c in used if c not in spec and c.isupper() and "_" in c}
    if stray:
        problems.append(f"error codes not defined by the architecture: {sorted(stray)}")
    return problems


def check_controls(files: SkillFiles) -> list[str]:
    """Admin commands may appear only as something the user runs (L11)."""
    problems = []
    for rel, text in files.texts.items():
        for lineno, line in enumerate(text.splitlines(), 1):
            if ADMIN_COMMAND_RE.search(line) and not USER_FRAMING_RE.search(line):
                problems.append(f"{rel}:{lineno}: admin command not framed as the user's action")
    return problems


def check_excluded_features(files: SkillFiles) -> list[str]:
    return [f"{rel}: mentions the portable memory-file workflow (OPEN-17 not adopted)"
            for rel, text in files.texts.items() if EXCLUDED_FEATURE_RE.search(text)]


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


def check_skill(root: Path, spec_path: Path | None = None) -> list[str]:
    files = SkillFiles.load(root)
    spec_text = spec_path.read_text(encoding="utf-8") if spec_path and spec_path.exists() else None
    problems: list[str] = []
    for check in (check_structure, check_frontmatter, check_references, check_rules,
                  check_tools, check_controls, check_excluded_features, check_json_examples,
                  check_personal_data):
        problems.extend(check(files))
    problems.extend(check_error_codes(files, spec_text))
    return problems


if __name__ == "__main__":
    import sys
    repo = Path(__file__).resolve().parents[1]
    found = check_skill(repo / "skill" / SKILL_NAME, repo / "docs" / "LALLITE_ARCHITECTURE_v1.md")
    for p in found:
        print(f"FAIL: {p}")
    print("skill check:", "OK" if not found else f"{len(found)} problem(s)")
    sys.exit(1 if found else 0)

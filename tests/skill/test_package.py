"""Packaging produces a deterministic, verified Agensi zip and refuses a broken skill."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import package_skill as pkg

REPO = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO / "skill" / "lallite"
SPEC = REPO / "docs" / "LALLITE_ARCHITECTURE_v1.md"


def run(tmp_path: Path, skill_dir: Path = SKILL_DIR, version: str = "0.1.0") -> int:
    return pkg.main(["--version", version, "--out", str(tmp_path), "--skill-dir", str(skill_dir),
                     "--spec", str(SPEC)])


def test_builds_valid_archive(tmp_path: Path) -> None:
    assert run(tmp_path) == 0
    archive = tmp_path / "lallite-skill-0.1.0.zip"
    assert archive.exists()
    assert archive.stat().st_size <= pkg.MAX_ARCHIVE_BYTES
    with zipfile.ZipFile(archive) as zf:
        names = sorted(zf.namelist())
    assert names == sorted([
        "lallite/SKILL.md",
        "lallite/references/companion-setup.md",
        "lallite/references/memory-workflows.md",
        "lallite/references/privacy.md",
        "lallite/references/project-context.md",
        "lallite/references/research-workflow.md",
        "lallite/references/troubleshooting.md",
    ])
    assert pkg.verify(SKILL_DIR, archive) == []


def test_archive_is_deterministic(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    assert run(a) == 0 and run(b) == 0
    assert pkg.sha256(a / "lallite-skill-0.1.0.zip") == pkg.sha256(b / "lallite-skill-0.1.0.zip")


def test_archive_unzips_to_single_skill_folder(tmp_path: Path) -> None:
    assert run(tmp_path) == 0
    target = tmp_path / "skills"
    with zipfile.ZipFile(tmp_path / "lallite-skill-0.1.0.zip") as zf:
        zf.extractall(target)
    assert [p.name for p in target.iterdir()] == ["lallite"]
    assert (target / "lallite" / "SKILL.md").read_bytes() == (SKILL_DIR / "SKILL.md").read_bytes()


def test_refuses_to_package_broken_skill(tmp_path: Path) -> None:
    broken = tmp_path / "src" / "lallite"
    shutil.copytree(SKILL_DIR, broken)
    (broken / "references" / "privacy.md").unlink()
    assert run(tmp_path / "out", skill_dir=broken) == 1
    assert not (tmp_path / "out" / "lallite-skill-0.1.0.zip").exists()


def test_verify_detects_tampered_archive(tmp_path: Path) -> None:
    assert run(tmp_path) == 0
    archive = tmp_path / "lallite-skill-0.1.0.zip"
    with zipfile.ZipFile(archive, "a") as zf:
        zf.writestr("lallite/run.sh", "echo hi\n")
        zf.writestr("../escape.md", "x")
    problems = pkg.verify(SKILL_DIR, archive)
    assert any("non-markdown entry" in p for p in problems)
    assert any("unsafe path" in p for p in problems)
    assert any("!= source" in p for p in problems)

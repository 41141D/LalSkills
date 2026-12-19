"""Packaging produces a deterministic, verified Agensi zip and refuses a broken skill."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import package_skill as pkg

REPO = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO / "lallite"


def run(tmp_path: Path, skill_dir: Path = SKILL_DIR, version: str = "0.1.1") -> int:
    return pkg.main(["--version", version, "--out", str(tmp_path), "--skill-dir", str(skill_dir)])


def test_builds_valid_archive(tmp_path: Path) -> None:
    assert run(tmp_path) == 0
    archive = tmp_path / "lallite-skill-0.1.1.zip"
    assert archive.exists()
    assert archive.stat().st_size <= pkg.MAX_TEXT_BYTES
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
    assert pkg.sha256(a / "lallite-skill-0.1.1.zip") == pkg.sha256(b / "lallite-skill-0.1.1.zip")


def test_archive_unzips_to_single_skill_folder(tmp_path: Path) -> None:
    assert run(tmp_path) == 0
    target = tmp_path / "skills"
    with zipfile.ZipFile(tmp_path / "lallite-skill-0.1.1.zip") as zf:
        zf.extractall(target)
    assert [p.name for p in target.iterdir()] == ["lallite"]
    assert (target / "lallite" / "SKILL.md").read_bytes() == (SKILL_DIR / "SKILL.md").read_bytes()


def test_refuses_to_package_broken_skill(tmp_path: Path) -> None:
    broken = tmp_path / "src" / "lallite"
    shutil.copytree(SKILL_DIR, broken)
    (broken / "references" / "privacy.md").unlink()
    assert run(tmp_path / "out", skill_dir=broken) == 1
    assert not (tmp_path / "out" / "lallite-skill-0.1.1.zip").exists()


def test_verify_detects_tampered_archive(tmp_path: Path) -> None:
    assert run(tmp_path) == 0
    archive = tmp_path / "lallite-skill-0.1.1.zip"
    with zipfile.ZipFile(archive, "a") as zf:
        zf.writestr("lallite/run.sh", "echo hi\n")
        zf.writestr("../escape.md", "x")
    problems = pkg.verify(SKILL_DIR, archive)
    assert any("unexpected entry" in p for p in problems)
    assert any("unsafe path" in p for p in problems)
    assert any("!= source" in p for p in problems)


def test_full_archive_carries_the_companion_wheel(tmp_path: Path) -> None:
    assert pkg.main(["--out", str(tmp_path), "--with-companion"]) == 0
    archive = tmp_path / "lallite-skill-full-0.1.1.zip"
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        wheel = [n for n in names if n.startswith("lallite/assets/")]
        assert wheel == ["lallite/assets/lallite-0.1.1-py3-none-any.whl"]
        import io
        inner = zipfile.ZipFile(io.BytesIO(zf.read(wheel[0]))).namelist()
    assert "lallite/core/migrations/0001_initial.sql" in inner
    assert not [n for n in inner if n.startswith("tests/")]
    assert archive.stat().st_size <= pkg.MAX_FULL_BYTES

"""Build and verify the Agensi zips for the LalLite skill.

Usage:
    python tools/package_skill.py [--version 0.1.2] [--out dist] [--with-companion]

Produces ``lallite-skill-<version>.zip`` (text only), or with ``--with-companion``
``lallite-skill-full-<version>.zip``, which also carries the companion wheel in
``lallite/assets/`` for the guided install. Each zip has one top-level folder ``lallite/``,
which users unzip into their agent's skills folder (for example ``~/.claude/skills/``).

Steps: run every static check; stage the files; write a deterministic zip (sorted entries,
fixed timestamps and permissions); re-open and verify it against the staged tree.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_check import SKILL_NAME, check_skill  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
MAX_TEXT_BYTES = 100 * 1024
MAX_FULL_BYTES = 1024 * 1024
FIXED_DATE = (2026, 1, 1, 0, 0, 0)
FILE_MODE = 0o644 << 16


def source_files(skill_dir: Path) -> list[Path]:
    return sorted(p for p in skill_dir.rglob("*") if p.is_file())


def build_wheel(dest: Path) -> Path:
    """Build the companion wheel from this repository (no dependencies bundled)."""
    subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-q", "-w", str(dest), str(REPO)],
                   check=True)
    wheels = sorted(dest.glob("lallite-*-py3-none-any.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected one wheel, found {wheels}")
    return wheels[0]


def build(skill_dir: Path, archive: Path) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in source_files(skill_dir):
            info = zipfile.ZipInfo(f"{SKILL_NAME}/{path.relative_to(skill_dir).as_posix()}", date_time=FIXED_DATE)
            info.external_attr = FILE_MODE
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())


def verify(skill_dir: Path, archive: Path, max_bytes: int = MAX_TEXT_BYTES) -> list[str]:
    problems: list[str] = []
    if archive.stat().st_size > max_bytes:
        problems.append(f"archive is {archive.stat().st_size} bytes (max {max_bytes})")
    expected = {f"{SKILL_NAME}/{p.relative_to(skill_dir).as_posix()}": p for p in source_files(skill_dir)}
    with zipfile.ZipFile(archive) as zf:
        if zf.testzip():
            problems.append("corrupt entry")
        names = zf.namelist()
        for name in names:
            parts = name.split("/")
            if name.startswith("/") or ".." in parts or "\\" in name:
                problems.append(f"unsafe path in archive: {name}")
            if parts[0] != SKILL_NAME:
                problems.append(f"entry outside {SKILL_NAME}/: {name}")
            if not (name.endswith(".md") or (len(parts) == 3 and parts[1] == "assets" and name.endswith(".whl"))):
                problems.append(f"unexpected entry: {name}")
        if sorted(names) != sorted(expected):
            problems.append(f"archive entries {sorted(names)} != source {sorted(expected)}")
        for name, src in expected.items():
            if name in names and zf.read(name) != src.read_bytes():
                problems.append(f"content mismatch: {name}")
    return problems


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", default="0.1.2")
    parser.add_argument("--out", type=Path, default=REPO / "dist")
    parser.add_argument("--skill-dir", type=Path, default=REPO / SKILL_NAME)
    parser.add_argument("--with-companion", action="store_true")
    parser.add_argument("--wheel", type=Path, help="use this prebuilt companion wheel")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / SKILL_NAME
        shutil.copytree(args.skill_dir, staged, ignore=shutil.ignore_patterns("assets"))
        if args.with_companion:
            wheel = args.wheel or build_wheel(Path(tmp) / "wheel")
            (staged / "assets").mkdir()
            shutil.copy2(wheel, staged / "assets" / wheel.name)
        problems = check_skill(staged)
        if problems:
            for p in problems:
                print(f"FAIL: {p}", file=sys.stderr)
            print("refusing to package: skill check failed", file=sys.stderr)
            return 1
        name = f"lallite-skill-full-{args.version}.zip" if args.with_companion else f"lallite-skill-{args.version}.zip"
        archive = args.out / name
        build(staged, archive)
        problems = verify(staged, archive, MAX_FULL_BYTES if args.with_companion else MAX_TEXT_BYTES)
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        archive.unlink(missing_ok=True)
        return 1
    print(f"built {archive} ({archive.stat().st_size} bytes, sha256 {sha256(archive)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Build and verify the Agensi zip for the LalLite skill (stdlib only).

Usage:
    python tools/package_skill.py [--version 0.1.0] [--out dist]

Steps:
1. Run every static check in ``tools/skill_check.py``; refuse to package on failure.
2. Write ``<out>/lallite-skill-<version>.zip`` with a single top-level folder
   ``lallite/`` (what users unzip into their agent's skills directory).
   The archive is deterministic: sorted entries, fixed timestamps, fixed permissions.
3. Re-open the archive and verify it against the source tree.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_check import SKILL_NAME, check_skill  # noqa: E402

MAX_ARCHIVE_BYTES = 100 * 1024            # §15.4: skill zip <= 100 KB
FIXED_DATE = (2026, 1, 1, 0, 0, 0)
FILE_MODE = 0o644 << 16


def source_files(skill_dir: Path) -> list[Path]:
    return sorted(p for p in skill_dir.rglob("*") if p.is_file())


def build(skill_dir: Path, archive: Path) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in source_files(skill_dir):
            arcname = f"{SKILL_NAME}/{path.relative_to(skill_dir).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=FIXED_DATE)
            info.external_attr = FILE_MODE
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())


def verify(skill_dir: Path, archive: Path) -> list[str]:
    problems: list[str] = []
    size = archive.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        problems.append(f"archive is {size} bytes (max {MAX_ARCHIVE_BYTES})")
    expected = {f"{SKILL_NAME}/{p.relative_to(skill_dir).as_posix()}": p for p in source_files(skill_dir)}
    with zipfile.ZipFile(archive) as zf:
        bad = zf.testzip()
        if bad:
            problems.append(f"corrupt entry: {bad}")
        names = zf.namelist()
        for name in names:
            parts = name.split("/")
            if name.startswith("/") or ".." in parts or "\\" in name:
                problems.append(f"unsafe path in archive: {name}")
            if parts[0] != SKILL_NAME:
                problems.append(f"entry outside {SKILL_NAME}/: {name}")
            if not name.endswith(".md"):
                problems.append(f"non-markdown entry: {name}")
        if sorted(names) != sorted(expected):
            problems.append(f"archive entries {sorted(names)} != source {sorted(expected)}")
        for name, src in expected.items():
            if name in names and zf.read(name) != src.read_bytes():
                problems.append(f"content mismatch: {name}")
    return problems


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", default="0.1.0")
    parser.add_argument("--out", type=Path, default=repo / "dist")
    parser.add_argument("--skill-dir", type=Path, default=repo / "skill" / SKILL_NAME)
    parser.add_argument("--spec", type=Path, default=repo / "docs" / "LALLITE_ARCHITECTURE_v1.md")
    args = parser.parse_args(argv)

    problems = check_skill(args.skill_dir, args.spec)
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        print("refusing to package: skill check failed", file=sys.stderr)
        return 1

    archive = args.out / f"lallite-skill-{args.version}.zip"
    build(args.skill_dir, archive)
    problems = verify(args.skill_dir, archive)
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        archive.unlink(missing_ok=True)
        return 1
    print(f"built {archive} ({archive.stat().st_size} bytes, sha256 {sha256(archive)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

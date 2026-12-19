"""IDs, clock, hashing and text normalisation (architecture §6.1, §11.3)."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

ID_RE = {p: re.compile(rf"^{p}_[0-9a-f]{{32}}$") for p in
         ("mem", "ent", "rel", "evd", "prj", "pfl", "snp", "perm", "cfl", "aud", "imp", "cas")}


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def is_id(value: Any, prefix: str) -> bool:
    return isinstance(value, str) and (value == "ent_user" if prefix == "ent" and value == "ent_user"
                                       else bool(ID_RE[prefix].match(value)))


class Clock:
    """UTC wall clock producing fixed-width ISO timestamps. Tests replace ``now``."""

    def __init__(self) -> None:
        self._fixed: datetime | None = None

    def now_dt(self) -> datetime:
        return self._fixed or datetime.now(timezone.utc)

    def now(self) -> str:
        return fmt(self.now_dt())

    def set(self, value: datetime | None) -> None:   # for tests
        self._fixed = value

    def advance(self, seconds: float) -> None:       # for tests
        self._fixed = self.now_dt() + timedelta(seconds=seconds)


def fmt(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def normalize(text: str) -> str:
    """NFKC, case-fold, collapse whitespace, strip trailing punctuation (§11.3)."""
    t = unicodedata.normalize("NFKC", text).casefold()
    t = re.sub(r"\s+", " ", t).strip()
    return t.rstrip(".!?;:, ")


def content_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", normalize(text)))


def jaccard(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta | tb else 1.0


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def file_sha256(path: str, limit: int | None = None) -> str | None:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 16):
            size += len(chunk)
            if limit is not None and size > limit:
                return None
            h.update(chunk)
    return "sha256:" + h.hexdigest()

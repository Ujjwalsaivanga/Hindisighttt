"""Atomic, file-locked JSON store for WhyGuard's local memory backend."""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def build_index(items: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Build a lookup index keyed by `file::function` -> list of memory IDs."""
    index: dict[str, list[str]] = {}
    for item in items:
        meta = item.get("metadata") or {}
        file_val = str(meta.get("file") or "").strip().lower()
        fn_val = str(meta.get("function") or "").strip()
        key = f"{file_val}::{fn_val}"
        index.setdefault(key, []).append(str(item.get("id") or ""))
    return index


class JsonStore:
    """Thread/process-safe JSON store with atomic writes and corrupt-file recovery."""

    def __init__(self, store_path: Path | None = None, stderr: Any = None) -> None:
        self.store_path = store_path or (Path.cwd() / ".whyguard" / "store.json")
        self.lock_path = self.store_path.with_suffix(".lock")
        self._stderr = stderr

    def _err(self) -> Any:
        return self._stderr or sys.stderr

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _backup_corrupt(self) -> Path:
        ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = self.store_path.parent / f"store.corrupt-{ts}.json"
        counter = 1
        while backup_path.exists():
            backup_path = self.store_path.parent / f"store.corrupt-{ts}-{counter}.json"
            counter += 1
        os.replace(self.store_path, backup_path)
        print(
            f"warning: corrupt store backed up to {backup_path.name}; starting empty",
            file=self._err(),
        )
        return backup_path

    def _read_unlocked(self) -> list[dict[str, Any]]:
        if not self.store_path.exists():
            return []
        try:
            raw = self.store_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._backup_corrupt()
            return []

        if isinstance(data, list):
            return [entry for entry in data if isinstance(entry, dict)]
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return [entry for entry in data["items"] if isinstance(entry, dict)]

        self._backup_corrupt()
        return []

    def _write_unlocked(self, items: list[dict[str, Any]]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 2,
            "items": items,
            "index": build_index(items),
        }
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.store_path.parent,
                prefix=".store-",
                suffix=".tmp",
                delete=False,
            ) as tmp_f:
                tmp_path = Path(tmp_f.name)
                json.dump(payload, tmp_f, indent=2, ensure_ascii=False)
                tmp_f.write("\n")
                tmp_f.flush()
                os.fsync(tmp_f.fileno())
            os.replace(tmp_path, self.store_path)
        except Exception:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    def load_items(self) -> list[dict[str, Any]]:
        """Load all stored memory entries safely under lock."""
        with self._locked():
            return self._read_unlocked()

    def append_item(self, item: dict[str, Any]) -> None:
        """Atomically append one memory entry under exclusive lock."""
        with self._locked():
            items = self._read_unlocked()
            items.append(item)
            self._write_unlocked(items)

    def get_index(self) -> dict[str, list[str]]:
        """Return the `file::function` index for all stored items."""
        with self._locked():
            return build_index(self._read_unlocked())

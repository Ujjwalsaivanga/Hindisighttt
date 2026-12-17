"""Memory backend protocol, deterministic MockBackend, and HindsightBackend stub."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Protocol

from wg.schema import normalize_tags


class BackendUnavailableError(RuntimeError):
    """Raised when the requested memory backend cannot be reached or initialized."""


class MemoryBackend(Protocol):
    name: str

    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str: ...

    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]: ...

    def reflect(self, query: str, budget: str = "mid") -> str: ...


# Deterministic keyword sets for MockBackend.reflect
_RISKY_WORDS = {
    "remove",
    "delete",
    "disable",
    "drop",
    "reduce",
    "lower",
    "shorten",
    "bypass",
    "skip",
    "raise",
    "increase",
}
_BENIGN_WORDS = {"rename", "comment", "typo", "format", "log", "docstring"}

_OBSOLETE_PHRASES = (
    "deprecated",
    "removed",
    "migrated",
    "replaced",
    "no longer",
    "shut down",
    "decommission",
    "timeout is now",
    "increased to",
    "limit removed",
)
_STILL_VALID_PHRASES = ("still", "unchanged", "remains")


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_]+", text.lower()))


class MockBackend:
    """Deterministic, offline file-backed memory store for WhyGuard.

    Stores memories in `.whyguard/mock_store.json`. Never touches the network.
    """

    name = "mock"

    def __init__(self, store_path: Path | None = None) -> None:
        self.store_path = store_path or (Path.cwd() / ".whyguard" / "mock_store.json")

    def _load(self) -> list[dict[str, Any]]:
        if not self.store_path.exists():
            return []
        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    def _save(self, items: list[dict[str, Any]]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(
            json.dumps(items, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str:
        items = self._load()
        norm_tags = normalize_tags(tags)
        mem_id = f"mock-{uuid.uuid4().hex[:12]}"
        items.append(
            {
                "id": mem_id,
                "text": content,
                "tags": norm_tags,
                "metadata": metadata,
                "context": context,
            }
        )
        self._save(items)
        return mem_id

    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]:
        """Score stored memories by tag match (`file:` / `fn:` first) and keyword overlap."""
        items = self._load()
        query_tags = set(normalize_tags(tags))
        file_tags = {t for t in query_tags if t.startswith("file:")}
        fn_tags = {t for t in query_tags if t.startswith("fn:")}
        q_tokens = _tokenize(query)

        scored: list[tuple[int, dict[str, Any]]] = []
        for item in items:
            item_tags = set(normalize_tags(item.get("tags", [])))
            # When querying for a specific file, require that file tag to match.
            if file_tags and not (file_tags & item_tags):
                continue

            score = 0
            if file_tags & item_tags:
                score += 10
            if fn_tags and (fn_tags & item_tags):
                score += 5
            score += len(query_tags & item_tags)

            meta = item.get("metadata") or {}
            searchable = f"{meta.get('reason', '')} {meta.get('constraint', '')} {item.get('text', '')}"
            score += len(q_tokens & _tokenize(searchable))

            if score > 0 or not file_tags:
                scored.append(
                    (
                        score,
                        {
                            "id": item["id"],
                            "text": item["text"],
                            "tags": item.get("tags", []),
                            "metadata": meta,
                        },
                    )
                )

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [entry for _, entry in scored[:5]]

    def reflect(self, query: str, budget: str = "mid") -> str:
        """Apply deterministic keyword rules to the structured reflection prompt."""
        lower_q = query.lower()

        if "mode: reevaluate" in lower_q:
            fact_match = re.search(r"new_fact:\s*(.+)", query, re.IGNORECASE | re.DOTALL)
            fact_text = (fact_match.group(1) if fact_match else query).lower()
            if any(phrase in fact_text for phrase in _OBSOLETE_PHRASES):
                return "OBSOLETE: New fact indicates the original constraint or dependency no longer applies."
            if any(phrase in fact_text for phrase in _STILL_VALID_PHRASES):
                return "STILL_VALID: New fact confirms the stored rationale and constraint remain valid."
            return "UNCERTAIN: New fact does not conclusively confirm or invalidate the stored rationale."

        # Default: CHECK mode
        change_match = re.search(
            r"proposed_change:\s*(.*?)(?:\nconstraints?:|\nevidence:|\Z)",
            query,
            re.IGNORECASE | re.DOTALL,
        )
        change_text = (change_match.group(1) if change_match else query).lower()
        change_tokens = _tokenize(change_text)

        constraint_match = re.search(r"constraints?:\s*(.*)", query, re.IGNORECASE | re.DOTALL)
        has_constraint = bool(
            constraint_match and constraint_match.group(1).strip() and constraint_match.group(1).strip().lower() != "none"
        )

        has_risky = bool(change_tokens & _RISKY_WORDS)
        has_benign = bool(change_tokens & _BENIGN_WORDS)

        if has_risky and has_constraint:
            return "RISK: Proposed change may violate the stored constraint on this code."
        if has_benign and not has_risky:
            return "SAFE: Proposed change appears benign and does not affect stored constraints."
        return "RE_EVALUATE: Proposed change requires manual review against the stored rationale."


class HindsightBackend:
    """Adapter for the real Hindsight SDK.

    All SDK calls remain unverified until `hindsight-client` is installed and
    verified against the protocol in NOTES_hindsight_api.md.
    """

    name = "hindsight"

    @staticmethod
    def health_check(timeout: float = 2.0) -> tuple[bool, str]:
        if importlib.util.find_spec("hindsight_client") is None:
            return False, "hindsight-client package is not installed"
        if not os.environ.get("HINDSIGHT_API_LLM_API_KEY"):
            return False, "missing environment variable HINDSIGHT_API_LLM_API_KEY"
        return False, "UNVERIFIED: hindsight_client SDK surface not verified"

    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str:
        raise NotImplementedError("UNVERIFIED: hindsight_client.retain signature not verified")

    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]:
        raise NotImplementedError("UNVERIFIED: hindsight_client.recall signature not verified")

    def reflect(self, query: str, budget: str = "mid") -> str:
        raise NotImplementedError("UNVERIFIED: hindsight_client.reflect signature not verified")


def get_backend(
    mode: str | None = None,
    allow_fallback: bool | None = None,
    store_path: Path | None = None,
    stderr: Any = None,
) -> MemoryBackend:
    """Select the memory backend according to WHYGUARD_MODE and availability."""
    import sys

    err = stderr or sys.stderr
    selected_mode = (mode if mode is not None else os.environ.get("WHYGUARD_MODE", "")).strip().lower()
    fallback_allowed = (
        allow_fallback
        if allow_fallback is not None
        else os.environ.get("WHYGUARD_ALLOW_FALLBACK", "") == "1"
    )

    if selected_mode == "mock":
        return MockBackend(store_path=store_path)

    if selected_mode == "hindsight":
        ok, reason = HindsightBackend.health_check(timeout=2.0)
        if ok:
            return HindsightBackend()
        if fallback_allowed:
            print(f"backend=mock (hindsight unavailable: {reason})", file=err)
            return MockBackend(store_path=store_path)
        raise BackendUnavailableError(f"Hindsight backend unavailable: {reason}")

    if selected_mode and selected_mode not in ("mock", "hindsight"):
        raise BackendUnavailableError(f"Unknown WHYGUARD_MODE: {selected_mode}")

    # Default (unset): try Hindsight with 2s timeout, fall back to MockBackend
    ok, reason = HindsightBackend.health_check(timeout=2.0)
    if ok:
        return HindsightBackend()
    print(f"backend=mock (hindsight unavailable: {reason})", file=err)
    return MockBackend(store_path=store_path)

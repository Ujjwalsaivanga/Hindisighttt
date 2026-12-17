"""Memory backend protocol, deterministic MockBackend, and real HindsightBackend."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Protocol

from wg.schema import normalize_tags
from wg.store import JsonStore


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


def _encode_hindsight_metadata(metadata: dict[str, Any]) -> dict[str, str]:
    encoded: dict[str, str] = {}
    for key, value in metadata.items():
        if value is None:
            continue
        if isinstance(value, str):
            encoded[key] = value
        else:
            encoded[key] = json.dumps(value, ensure_ascii=False)
    return encoded


def _decode_hindsight_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    decoded: dict[str, Any] = {}
    for key, value in metadata.items():
        if key in ("line_range", "related") and isinstance(value, str):
            try:
                decoded[key] = json.loads(value)
                continue
            except json.JSONDecodeError:
                pass
        decoded[key] = value
    return decoded


class MockBackend:
    """Deterministic, offline file-backed memory store for WhyGuard.

    Stores memories atomically in `.whyguard/store.json`. Never opens a socket.
    """

    name = "mock"

    def __init__(self, store_path: Path | None = None, stderr: Any = None) -> None:
        self.store = JsonStore(store_path=store_path, stderr=stderr)
        self.store_path = self.store.store_path

    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str:
        norm_tags = normalize_tags(tags)
        mem_id = str(metadata.get("id") or f"mock-{uuid.uuid4().hex[:12]}")
        self.store.append_item(
            {
                "id": mem_id,
                "text": content,
                "tags": norm_tags,
                "metadata": metadata,
                "context": context,
            }
        )
        return mem_id

    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]:
        """Score stored memories by tag overlap (`file:`/`fn:` first) and keyword overlap."""
        items = self.store.load_items()
        query_tags = set(normalize_tags(tags))
        file_tags = {t for t in query_tags if t.startswith("file:")}
        fn_tags = {t for t in query_tags if t.startswith("fn:")}
        q_tokens = _tokenize(query)
        q_clean = query.strip()

        scored: list[tuple[int, dict[str, Any]]] = []
        for item in items:
            item_tags = set(normalize_tags(item.get("tags", [])))
            if file_tags and not (file_tags & item_tags):
                continue

            meta = item.get("metadata") or {}
            item_id = str(meta.get("id") or item.get("id") or "")

            score = 0
            if q_clean and item_id == q_clean:
                score += 100
            if file_tags & item_tags:
                score += 10
            if fn_tags and (fn_tags & item_tags):
                score += 5
            score += len(query_tags & item_tags)

            searchable = f"{item_id} {meta.get('reason', '')} {meta.get('constraint', '')} {item.get('text', '')}"
            score += len(q_tokens & _tokenize(searchable))

            if score > 0 or not file_tags:
                scored.append(
                    (
                        score,
                        {
                            "id": item_id,
                            "text": item["text"],
                            "tags": item.get("tags", []),
                            "metadata": meta,
                        },
                    )
                )

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [entry for _, entry in scored[:5]]

    def list_all(self) -> list[dict[str, Any]]:
        """Return all stored memories formatted consistently with `recall`."""
        return [
            {
                "id": str((item.get("metadata") or {}).get("id") or item.get("id") or ""),
                "text": item.get("text", ""),
                "tags": item.get("tags", []),
                "metadata": item.get("metadata") or {},
            }
            for item in self.store.load_items()
        ]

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

        change_match = re.search(
            r"proposed_change:\s*(.*?)(?:\nconstraints?:|\nevidence:|\Z)",
            query,
            re.IGNORECASE | re.DOTALL,
        )
        change_text = (change_match.group(1) if change_match else query).lower()
        change_tokens = _tokenize(change_text)

        constraint_match = re.search(
            r"constraints?:\s*(.*?)(?:\nevidence:|\Z)",
            query,
            re.IGNORECASE | re.DOTALL,
        )
        has_constraint = bool(
            constraint_match
            and constraint_match.group(1).strip()
            and constraint_match.group(1).strip().lower() != "none"
        )

        has_risky = bool(change_tokens & _RISKY_WORDS)
        has_benign = bool(change_tokens & _BENIGN_WORDS)

        if has_risky and has_constraint:
            return "RISK: Proposed change may violate the stored constraint on this code."
        if has_benign and not has_risky:
            return "SAFE: Proposed change appears benign and does not affect stored constraints."
        return "RE_EVALUATE: Proposed change requires manual review against the stored rationale."


class HindsightBackend:
    """Real Hindsight adapter backed by the verified `hindsight-client` SDK.

    `hindsight_client` is imported lazily inside `__init__` so offline mock runs
    never import SDK dependencies.
    """

    name = "hindsight"

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        bank_id: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        try:
            from hindsight_client import Hindsight
        except ImportError as exc:
            raise RuntimeError("hindsight-client not installed: pip install hindsight-client") from exc

        self.base_url = (base_url or os.environ.get("HINDSIGHT_BASE_URL") or "http://localhost:8888").rstrip("/")
        self.api_key = api_key or os.environ.get("HINDSIGHT_API_KEY") or os.environ.get("HINDSIGHT_API_LLM_API_KEY")
        self.bank_id = bank_id or os.environ.get("HINDSIGHT_BANK_ID") or "whyguard"
        self.client = Hindsight(base_url=self.base_url, api_key=self.api_key, timeout=timeout)

    def close(self) -> None:
        self.client.close()

    @classmethod
    def health_check(cls, timeout: float = 2.0) -> tuple[bool, str]:
        """Verify SDK availability, required credentials, and server reachability."""
        try:
            from hindsight_client import Hindsight  # noqa: F401
        except ImportError:
            return False, "hindsight-client not installed: pip install hindsight-client"

        api_key = os.environ.get("HINDSIGHT_API_KEY") or os.environ.get("HINDSIGHT_API_LLM_API_KEY")
        if not api_key and os.environ.get("HINDSIGHT_ALLOW_NO_AUTH") != "1":
            return False, "missing environment variable HINDSIGHT_API_LLM_API_KEY"

        base_url = (os.environ.get("HINDSIGHT_BASE_URL") or "http://localhost:8888").rstrip("/")
        client = None
        try:
            client = cls(base_url=base_url, api_key=api_key, timeout=timeout)
            client.client.get_version()
            return True, "ok"
        except Exception as exc:
            return False, f"cannot reach Hindsight at {base_url}: {exc}"
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception as close_exc:
                    print(f"warning: failed to close hindsight client: {close_exc}", file=sys.stderr)

    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str:
        norm_tags = normalize_tags(tags)
        doc_id = str(metadata.get("id") or "") or None
        resp = self.client.retain(
            bank_id=self.bank_id,
            content=content,
            context=context,
            document_id=doc_id,
            metadata=_encode_hindsight_metadata(metadata),
            tags=norm_tags,
        )
        return str(doc_id or resp.operation_id or f"hindsight-{self.bank_id}-{resp.items_count}")

    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]:
        norm_tags = normalize_tags(tags)
        resp = self.client.recall(
            bank_id=self.bank_id,
            query=query,
            tags=norm_tags or None,
            tags_match="all" if norm_tags else "any",
            budget=budget,
        )
        results: list[dict[str, Any]] = []
        for entry in resp.results[:5]:
            meta = _decode_hindsight_metadata(entry.metadata)
            results.append(
                {
                    "id": str(meta.get("id") or entry.id),
                    "text": entry.text,
                    "tags": list(entry.tags or []),
                    "metadata": meta,
                }
            )
        return results

    def reflect(self, query: str, budget: str = "mid") -> str:
        resp = self.client.reflect(
            bank_id=self.bank_id,
            query=query,
            budget=budget,
        )
        return resp.text


def get_backend(
    backend_choice: str | None = None,
    allow_fallback: bool | None = None,
    store_path: Path | None = None,
    stderr: Any = None,
) -> MemoryBackend:
    """Select the memory backend from `--backend`, `WHYGUARD_BACKEND`, or `WHYGUARD_MODE`."""
    err = stderr or sys.stderr
    raw_choice = (
        backend_choice
        if backend_choice is not None
        else (os.environ.get("WHYGUARD_BACKEND") or os.environ.get("WHYGUARD_MODE") or "auto")
    )
    selected = raw_choice.strip().lower() or "auto"
    fallback_allowed = (
        allow_fallback
        if allow_fallback is not None
        else os.environ.get("WHYGUARD_ALLOW_FALLBACK", "") == "1"
    )

    if selected == "mock":
        return MockBackend(store_path=store_path, stderr=err)

    if selected == "hindsight":
        ok, reason = HindsightBackend.health_check(timeout=2.0)
        if ok:
            return HindsightBackend()
        if fallback_allowed:
            print(f"backend=mock (hindsight unavailable: {reason})", file=err)
            return MockBackend(store_path=store_path, stderr=err)
        raise BackendUnavailableError(f"Hindsight backend unavailable: {reason}")

    if selected == "auto":
        ok, reason = HindsightBackend.health_check(timeout=2.0)
        if ok:
            return HindsightBackend()
        print(f"backend=mock (hindsight unavailable: {reason})", file=err)
        return MockBackend(store_path=store_path, stderr=err)

    raise BackendUnavailableError(f"Unknown backend selection: {selected}")

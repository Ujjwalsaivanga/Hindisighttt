"""Schema validation, path normalization, tagging, and content formatting."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from typing import Any


class ValidationError(ValueError):
    """Raised when CLI arguments or rationale payloads fail validation."""


def normalize_path(raw: str) -> str:
    """Normalize a file path to a repo-relative lowercase POSIX path.

    Rejects empty paths, absolute paths, Windows drive paths, and paths
    that traverse outside the repository root.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationError("file is required")

    cleaned = raw.strip().replace("\\", "/")

    # Reject absolute POSIX paths or Windows drive letters (e.g., C:/...)
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:/", cleaned):
        raise ValidationError(f"path must be repo-relative, got: {raw}")

    # Strip leading ./ segments
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]

    normalized = posixpath.normpath(cleaned)
    if normalized in ("", ".") or normalized == ".." or normalized.startswith("../"):
        raise ValidationError(f"path escapes repository root: {raw}")

    return normalized.lower()


def normalize_tags(tags: list[str]) -> list[str]:
    """Lowercase, trim, and deduplicate tags while preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for tag in tags:
        if not isinstance(tag, str):
            continue
        norm = tag.strip().lower()
        if norm and norm not in seen:
            seen.add(norm)
            result.append(norm)
    return result


def validate_rationale(item: Any, index: int | None = None) -> dict[str, str]:
    """Validate and normalize a single rationale object."""
    prefix = f"rationale[{index}]: " if index is not None else ""
    if not isinstance(item, dict):
        raise ValidationError(f"{prefix}expected JSON object")

    missing: list[str] = []
    for req in ("file", "reason"):
        val = item.get(req)
        if not isinstance(val, str) or not val.strip():
            missing.append(req)
    if missing:
        raise ValidationError(f"{prefix}missing required field(s): {', '.join(missing)}")

    norm_file = normalize_path(item["file"])
    return {
        "file": norm_file,
        "function": str(item.get("function") or "").strip(),
        "reason": str(item["reason"]).strip(),
        "constraint": str(item.get("constraint") or "").strip(),
        "source": str(item.get("source") or "").strip(),
        "author": str(item.get("author") or "").strip(),
        "review_after": str(item.get("review_after") or "").strip(),
    }


def compute_hash(rationale: dict[str, str]) -> str:
    """Compute a deterministic 12-char SHA-256 hex digest for deduplication."""
    payload = json.dumps(rationale, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def build_tags(rationale: dict[str, str], content_hash: str | None = None) -> list[str]:
    """Build normalized tags for a rationale memory."""
    tags = [
        "repo:whyguard",
        f"file:{rationale['file']}",
        f"fn:{rationale['function']}",
        "type:rationale",
    ]
    if content_hash:
        tags.append(f"hash:{content_hash}")
    return normalize_tags(tags)


def build_content(rationale: dict[str, str]) -> str:
    """Format a rationale into a structured memory string."""
    parts = [
        f"File: {rationale['file']}",
        f"Function: {rationale['function'] or '(module)'}",
        f"Reason: {rationale['reason']}",
    ]
    if rationale["constraint"]:
        parts.append(f"Constraint: {rationale['constraint']}")
    if rationale["source"]:
        parts.append(f"Source: {rationale['source']}")
    if rationale["author"]:
        parts.append(f"Author: {rationale['author']}")
    if rationale["review_after"]:
        parts.append(f"Review-After: {rationale['review_after']}")
    return "\n".join(parts)


def truncate_change(text: str, limit: int = 8000) -> str:
    """Truncate overly long change text to stay within prompt bounds."""
    if len(text) > limit:
        return text[:limit] + "[truncated]"
    return text

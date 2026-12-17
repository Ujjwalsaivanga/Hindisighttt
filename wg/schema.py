"""Schema validation, path normalization, tagging, and content formatting."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from pathlib import Path
from typing import Any


class ValidationError(ValueError):
    """Raised when CLI arguments or rationale payloads fail validation."""


_ALLOWED_STATUSES = {"active", "obsolete", "superseded", "uncertain", "deprecated"}


def slugify(value: str) -> str:
    """Convert text into a lowercase URL/ID-safe slug."""
    cleaned = re.sub(r"[^a-z0-9_]+", "-", value.strip().lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-")
    return cleaned or "item"


def read_text_safe(path: Path) -> str:
    """Read a UTF-8 text file, rejecting missing or binary files."""
    if not path.exists():
        raise ValidationError(f"file not found: {path}")
    if path.is_dir():
        raise ValidationError(f"expected file, got directory: {path}")
    raw_bytes = path.read_bytes()
    if b"\x00" in raw_bytes[:8192]:
        raise ValidationError(f"binary file not supported: {path}")
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(f"binary file not supported: {path}") from exc


def normalize_path(
    raw: str,
    repo_root: Path | None = None,
    check_binary: bool = False,
) -> str:
    """Normalize a file path to a repo-relative lowercase POSIX path.

    Resolves symlinks when the path exists on disk within `repo_root`.
    Rejects empty paths, absolute paths, Windows drive paths, binary files
    (when `check_binary=True` and the file exists), and paths escaping repo root.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationError("file is required")

    cleaned = raw.strip().replace("\\", "/")

    # Reject absolute POSIX paths or Windows drive letters (e.g., C:/...)
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:/", cleaned):
        raise ValidationError(f"path must be repo-relative, got: {raw}")

    while cleaned.startswith("./"):
        cleaned = cleaned[2:]

    normalized = posixpath.normpath(cleaned)
    if normalized in ("", ".") or normalized == ".." or normalized.startswith("../"):
        raise ValidationError(f"path escapes repository root: {raw}")

    root = (repo_root or Path.cwd()).resolve()
    candidate = root / normalized
    if candidate.is_symlink() or candidate.exists():
        resolved = candidate.resolve()
        try:
            rel = resolved.relative_to(root).as_posix()
        except ValueError as exc:
            raise ValidationError(f"path escapes repository root: {raw}") from exc
        if check_binary and resolved.is_file():
            read_text_safe(resolved)
        return rel.lower()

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


def _validate_line_range(raw_range: Any, prefix: str) -> list[int] | None:
    if raw_range is None:
        return None
    if not isinstance(raw_range, list) or len(raw_range) != 2:
        raise ValidationError(f"{prefix}line_range must be a 2-element [start, end] integer list")
    start, end = raw_range
    if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
        raise ValidationError(f"{prefix}line_range values must be integers")
    if start < 1 or end < start:
        raise ValidationError(f"{prefix}line_range must satisfy 1 <= start <= end")
    return [start, end]


def _validate_related(raw_related: Any, prefix: str) -> list[str]:
    if raw_related is None:
        return []
    if not isinstance(raw_related, list):
        raise ValidationError(f"{prefix}related must be a list of rationale IDs")
    out: list[str] = []
    for entry in raw_related:
        if not isinstance(entry, str) or not entry.strip():
            raise ValidationError(f"{prefix}related entries must be non-empty strings")
        out.append(entry.strip())
    return out


def validate_rationale(
    item: Any,
    index: int | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Validate and normalize a single v2 rationale object."""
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

    norm_file = normalize_path(item["file"], repo_root=repo_root)
    repo = str(item.get("repo") or "whyguard").strip().lower() or "whyguard"
    function = str(item.get("function") or "").strip()
    line_range = _validate_line_range(item.get("line_range"), prefix)
    related = _validate_related(item.get("related"), prefix)

    raw_status = str(item.get("status") or "active").strip().lower() or "active"
    if raw_status not in _ALLOWED_STATUSES:
        raise ValidationError(
            f"{prefix}invalid status {raw_status!r}; expected one of {sorted(_ALLOWED_STATUSES)}"
        )

    canonical_body: dict[str, Any] = {
        "repo": repo,
        "file": norm_file,
        "function": function,
        "line_range": line_range,
        "reason": str(item["reason"]).strip(),
        "constraint": str(item.get("constraint") or "").strip(),
        "source": str(item.get("source") or "").strip(),
        "author": str(item.get("author") or "").strip(),
        "created_at": str(item.get("created_at") or "").strip(),
        "review_after": str(item.get("review_after") or "").strip(),
        "related": related,
        "status": raw_status,
    }

    digest = _canonical_sha256(canonical_body)
    explicit_id = item.get("id")
    if explicit_id is not None:
        if not isinstance(explicit_id, str) or not explicit_id.strip():
            raise ValidationError(f"{prefix}id must be a non-empty string")
        rationale_id = explicit_id.strip()
    else:
        fn_slug = slugify(function) if function else slugify(Path(norm_file).stem)
        rationale_id = f"{slugify(repo)}-{fn_slug}-{digest[:8]}"

    return {
        "id": rationale_id,
        **canonical_body,
    }


def _canonical_sha256(rationale_fields: dict[str, Any]) -> str:
    payload = json.dumps(rationale_fields, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_hash(rationale: dict[str, Any]) -> str:
    """Compute a deterministic 12-char SHA-256 hex digest for deduplication."""
    body = {k: v for k, v in rationale.items() if k != "id"}
    return _canonical_sha256(body)[:12]


def build_tags(rationale: dict[str, Any], content_hash: str | None = None) -> list[str]:
    """Build normalized v2 tags for a rationale memory."""
    repo = str(rationale.get("repo") or "whyguard").strip().lower()
    status = str(rationale.get("status") or "active").strip().lower()
    tags = [
        f"repo:{repo}",
        f"file:{rationale['file']}",
        f"fn:{rationale['function']}",
        "type:rationale",
        f"status:{status}",
    ]
    if content_hash:
        tags.append(f"hash:{content_hash}")
    return normalize_tags(tags)


def build_content(rationale: dict[str, Any]) -> str:
    """Format a rationale into a structured memory string."""
    parts = [
        f"ID: {rationale['id']}",
        f"Repo: {rationale['repo']}",
        f"File: {rationale['file']}",
        f"Function: {rationale['function'] or '(module)'}",
    ]
    if rationale.get("line_range"):
        parts.append(f"Lines: {rationale['line_range'][0]}-{rationale['line_range'][1]}")
    parts.append(f"Reason: {rationale['reason']}")
    if rationale.get("constraint"):
        parts.append(f"Constraint: {rationale['constraint']}")
    if rationale.get("source"):
        parts.append(f"Source: {rationale['source']}")
    if rationale.get("author"):
        parts.append(f"Author: {rationale['author']}")
    if rationale.get("created_at"):
        parts.append(f"Created-At: {rationale['created_at']}")
    if rationale.get("review_after"):
        parts.append(f"Review-After: {rationale['review_after']}")
    if rationale.get("related"):
        parts.append(f"Related: {', '.join(rationale['related'])}")
    parts.append(f"Status: {rationale.get('status', 'active')}")
    return "\n".join(parts)


def truncate_change(text: str, limit: int = 8000) -> str:
    """Truncate overly long change text to stay within prompt bounds."""
    if len(text) > limit:
        return text[:limit] + "[truncated]"
    return text

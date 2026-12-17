"""Core orchestration for ingest, check, reevaluate, why, diff checking, and conflict detection."""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any

from wg.adapter import MemoryBackend
from wg.schema import (
    ValidationError,
    build_content,
    build_tags,
    compute_hash,
    normalize_path,
    read_text_safe,
    truncate_change,
    validate_rationale,
)

EXIT_OK = 0
EXIT_NO_RATIONALE = 2
EXIT_BACKEND_UNAVAILABLE = 3
EXIT_INVALID_INPUT = 4
EXIT_CONFLICT = 5

_TIME_UNIT_FACTORS = {
    "s": 1.0,
    "sec": 1.0,
    "secs": 1.0,
    "second": 1.0,
    "seconds": 1.0,
    "m": 60.0,
    "min": 60.0,
    "mins": 60.0,
    "minute": 60.0,
    "minutes": 60.0,
    "h": 3600.0,
    "hr": 3600.0,
    "hrs": 3600.0,
    "hour": 3600.0,
    "hours": 3600.0,
}


def _strip_markdown(text: str) -> str:
    cleaned = re.sub(r"[`*>#]+", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _parse_check_verdict(raw_answer: str, stderr: Any = None) -> tuple[str, str]:
    err = stderr or sys.stderr
    cleaned = _strip_markdown(raw_answer)
    upper = cleaned.upper()

    if re.search(r"\bSAFE(?:\s+TO\s+CHANGE)?\b", upper):
        verdict = "SAFE"
    elif re.search(r"\bRISK\b", upper):
        verdict = "RISK"
    elif re.search(r"\bRE[-_]?EVALUATE\b", upper):
        verdict = "RE_EVALUATE"
    else:
        verdict = "RE_EVALUATE"
        print(f"verdict_parse_fallback raw_answer={raw_answer!r}", file=err)

    explanation = re.sub(
        r"^(?:SAFE(?:\s+TO\s+CHANGE)?|RISK|RE[-_]?EVALUATE)\s*[:\-–]?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    if not explanation:
        explanation = cleaned
    return verdict, explanation[:400]


def _parse_reevaluate_verdict(raw_answer: str, stderr: Any = None) -> tuple[str, str]:
    err = stderr or sys.stderr
    cleaned = _strip_markdown(raw_answer)
    upper = cleaned.upper()

    if re.search(r"\bSTILL_VALID\b", upper):
        verdict = "STILL_VALID"
    elif re.search(r"\bOBSOLETE\b", upper):
        verdict = "OBSOLETE"
    elif re.search(r"\bUNCERTAIN\b", upper):
        verdict = "UNCERTAIN"
    else:
        verdict = "UNCERTAIN"
        print(f"verdict_parse_fallback raw_answer={raw_answer!r}", file=err)

    explanation = re.sub(
        r"^(?:STILL_VALID|OBSOLETE|UNCERTAIN)\s*[:\-–]?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    if not explanation:
        explanation = cleaned
    return verdict, explanation[:400]


def _is_stale(evidence: list[dict[str, Any]], stderr: Any = None) -> bool:
    err = stderr or sys.stderr
    today = dt.datetime.now(dt.timezone.utc).date()
    stale = False
    for item in evidence:
        meta = item.get("metadata") or {}
        review_after = str(meta.get("review_after") or "").strip()
        if not review_after:
            continue
        if not re.match(r"^\d{4}-\d{2}-\d{2}", review_after):
            print(
                f"warning: malformed review_after date {review_after!r}; treating as no expiry",
                file=err,
            )
            continue
        try:
            review_date = dt.date.fromisoformat(review_after[:10])
        except ValueError:
            print(
                f"warning: malformed review_after date {review_after!r}; treating as no expiry",
                file=err,
            )
            continue
        if review_date < today:
            stale = True
    return stale


def validate_rationales_payload(data: Any, repo_root: Path | None = None) -> list[dict[str, Any]]:
    """Validate parsed JSON payload (`{'rationales': [...]}` or bare list)."""
    if isinstance(data, dict):
        if "rationales" not in data or not isinstance(data["rationales"], list):
            raise ValidationError("JSON object must contain a 'rationales' list")
        items = data["rationales"]
    elif isinstance(data, list):
        items = data
    else:
        raise ValidationError("input JSON must be a list or {'rationales': [...]}")

    return [validate_rationale(item, idx, repo_root=repo_root) for idx, item in enumerate(items)]


def load_rationales_file(input_path: Path, repo_root: Path | None = None) -> list[dict[str, Any]]:
    """Read and validate rationales JSON from disk."""
    raw_text = read_text_safe(input_path)
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"invalid JSON in {input_path} at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc
    return validate_rationales_payload(data, repo_root=repo_root)


def _related_id_exists(backend: MemoryBackend, rel_id: str, batch_ids: set[str]) -> bool:
    if rel_id in batch_ids:
        return True
    recalled = backend.recall(query=rel_id, tags=["type:rationale"])
    for item in recalled:
        meta_id = str((item.get("metadata") or {}).get("id") or "")
        if item.get("id") == rel_id or meta_id == rel_id:
            return True
    return False


def ingest_rationales(backend: MemoryBackend, rationales: list[dict[str, Any]]) -> dict[str, Any]:
    """Ingest rationales into the backend with content-hash deduplication and `related` checks."""
    batch_ids = {str(r["id"]) for r in rationales}
    for r in rationales:
        for rel_id in r.get("related", []):
            if not _related_id_exists(backend, rel_id, batch_ids):
                raise ValidationError(f"related rationale id not found: {rel_id}")

    ingested = 0
    deduped = 0
    updated = 0
    results: list[dict[str, str]] = []

    for r in rationales:
        c_hash = compute_hash(r)
        hash_tag = f"hash:{c_hash}"
        existing = backend.recall(
            query=f"{r['file']} {r['function']}",
            tags=[f"file:{r['file']}", f"fn:{r['function']}"],
        )
        existing_hashes = {
            t for item in existing for t in item.get("tags", []) if t.startswith("hash:")
        }
        same_fn_exists = any(
            f"fn:{r['function']}".lower() in [t.lower() for t in item.get("tags", [])]
            for item in existing
        )

        if hash_tag in existing_hashes:
            deduped += 1
            results.append(
                {
                    "id": str(r["id"]),
                    "file": r["file"],
                    "function": r["function"],
                    "status": "deduped",
                }
            )
            continue

        tags = build_tags(r, content_hash=c_hash)
        content = build_content(r)
        mem_id = backend.retain(
            content=content,
            metadata=r,
            tags=tags,
            context="whyguard_rationale",
        )
        if same_fn_exists:
            updated += 1
            status = "updated"
        else:
            ingested += 1
            status = "ingested"
        results.append(
            {
                "id": mem_id,
                "file": r["file"],
                "function": r["function"],
                "status": status,
            }
        )

    return {
        "ingested": ingested,
        "updated": updated,
        "deduped": deduped,
        "total": len(rationales),
        "items": results,
        "backend": backend.name,
    }


def check_change(
    backend: MemoryBackend,
    file_path: str,
    change_text: str,
    stderr: Any = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Recall rationale for a file and evaluate whether proposed change is safe."""
    norm_file = normalize_path(file_path, repo_root=repo_root, check_binary=True)
    bounded_change = truncate_change(change_text)
    evidence = backend.recall(
        query=f"{norm_file} {bounded_change[:200]}",
        tags=[f"file:{norm_file}"],
    )
    if not evidence:
        return (
            {
                "file": norm_file,
                "function": "",
                "verdict": "NO_RATIONALE",
                "reason": f"No stored rationale for {norm_file}.",
                "evidence": [],
                "stale": False,
                "backend": backend.name,
            },
            EXIT_NO_RATIONALE,
        )

    primary_fn = str((evidence[0].get("metadata") or {}).get("function") or "")
    constraints = [
        str((item.get("metadata") or {}).get("constraint") or "").strip()
        for item in evidence
        if str((item.get("metadata") or {}).get("constraint") or "").strip()
    ]
    prompt = (
        f"MODE: CHECK\n"
        f"file: {norm_file}\n"
        f"proposed_change: {bounded_change}\n"
        f"constraints: {'; '.join(constraints) if constraints else 'none'}\n"
        f"evidence: {' | '.join(item.get('text', '') for item in evidence)}"
    )
    raw_answer = backend.reflect(prompt, budget="mid")
    verdict, reason = _parse_check_verdict(raw_answer, stderr=stderr)
    return (
        {
            "file": norm_file,
            "function": primary_fn,
            "verdict": verdict,
            "reason": reason,
            "evidence": evidence,
            "stale": _is_stale(evidence, stderr=stderr),
            "backend": backend.name,
        },
        EXIT_OK,
    )


def parse_unified_diff(diff_text: str, repo_root: Path | None = None) -> dict[str, str]:
    """Parse a unified diff into `{normalized_file: changed_hunk_text}`."""
    file_hunks: dict[str, list[str]] = {}
    current_file: str | None = None
    minus_path: str | None = None

    def _clean_diff_path(raw: str) -> str | None:
        token = raw.strip().split("\t", 1)[0].strip()
        if not token or token == "/dev/null":
            return None
        if token.startswith("a/") or token.startswith("b/"):
            token = token[2:]
        try:
            return normalize_path(token, repo_root=repo_root)
        except ValidationError:
            return None

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split()
            minus_path = _clean_diff_path(parts[2]) if len(parts) >= 4 else None
            current_file = _clean_diff_path(parts[3]) if len(parts) >= 4 else minus_path
            continue
        if line.startswith("--- "):
            minus_path = _clean_diff_path(line[4:])
            continue
        if line.startswith("+++ "):
            plus_path = _clean_diff_path(line[4:])
            current_file = plus_path or minus_path
            continue
        if current_file is None:
            continue
        if line.startswith("@@") or line.startswith("+") or line.startswith("-"):
            file_hunks.setdefault(current_file, []).append(line)

    return {fpath: "\n".join(lines) for fpath, lines in file_hunks.items() if lines}


def check_diff_for_file(
    backend: MemoryBackend,
    file_path: str,
    diff_text: str,
    stderr: Any = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Check only the unified diff hunks touching `file_path`."""
    norm_file = normalize_path(file_path, repo_root=repo_root, check_binary=True)
    evidence = backend.recall(query=norm_file, tags=[f"file:{norm_file}"])
    if not evidence:
        return (
            {
                "file": norm_file,
                "function": "",
                "verdict": "NO_RATIONALE",
                "reason": f"No stored rationale for {norm_file}.",
                "evidence": [],
                "stale": False,
                "backend": backend.name,
            },
            EXIT_NO_RATIONALE,
        )

    hunks_by_file = parse_unified_diff(diff_text, repo_root=repo_root)
    if norm_file not in hunks_by_file:
        primary_fn = str((evidence[0].get("metadata") or {}).get("function") or "")
        return (
            {
                "file": norm_file,
                "function": primary_fn,
                "verdict": "SAFE",
                "reason": f"No diff hunks touch {norm_file}.",
                "evidence": evidence,
                "stale": _is_stale(evidence, stderr=stderr),
                "backend": backend.name,
            },
            EXIT_OK,
        )

    return check_change(
        backend,
        norm_file,
        hunks_by_file[norm_file],
        stderr=stderr,
        repo_root=repo_root,
    )


def check_all_diff_files(
    backend: MemoryBackend,
    diff_text: str,
    stderr: Any = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Evaluate all files present in a unified diff; return exit 5 on RISK/RE_EVALUATE."""
    hunks_by_file = parse_unified_diff(diff_text, repo_root=repo_root)
    results: list[dict[str, Any]] = []
    blocked = False

    for fpath in sorted(hunks_by_file):
        res, code = check_change(
            backend,
            fpath,
            hunks_by_file[fpath],
            stderr=stderr,
            repo_root=repo_root,
        )
        results.append(res)
        if code == EXIT_OK and res["verdict"] in ("RISK", "RE_EVALUATE"):
            blocked = True

    overall = "BLOCK" if blocked else "OK"
    exit_code = EXIT_CONFLICT if blocked else EXIT_OK
    return (
        {
            "verdict": overall,
            "blocked": blocked,
            "files_checked": len(results),
            "results": results,
            "backend": backend.name,
        },
        exit_code,
    )


def reevaluate_rationale(
    backend: MemoryBackend,
    file_path: str,
    fact: str,
    stderr: Any = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Re-evaluate whether stored rationales for a file still hold given a new fact."""
    norm_file = normalize_path(file_path, repo_root=repo_root, check_binary=True)
    if not fact.strip():
        raise ValidationError("fact is required")

    evidence = backend.recall(
        query=f"{norm_file} {fact[:200]}",
        tags=[f"file:{norm_file}"],
    )
    if not evidence:
        return (
            {
                "file": norm_file,
                "fact": fact,
                "still_valid": False,
                "verdict": "NO_RATIONALE",
                "explanation": f"No stored rationale for {norm_file}.",
                "evidence": [],
                "backend": backend.name,
            },
            EXIT_NO_RATIONALE,
        )

    prompt = (
        f"MODE: REEVALUATE\n"
        f"file: {norm_file}\n"
        f"evidence: {' | '.join(item.get('text', '') for item in evidence)}\n"
        f"new_fact: {fact}"
    )
    raw_answer = backend.reflect(prompt, budget="mid")
    verdict, explanation = _parse_reevaluate_verdict(raw_answer, stderr=stderr)
    return (
        {
            "file": norm_file,
            "fact": fact,
            "still_valid": verdict == "STILL_VALID",
            "verdict": verdict,
            "explanation": explanation,
            "evidence": evidence,
            "backend": backend.name,
        },
        EXIT_OK,
    )


def _extract_bound(constraint: str, kind: str) -> tuple[float, str | None] | None:
    if kind == "min":
        pattern = r"must be at least\s+(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?"
    else:
        pattern = r"must not exceed\s+(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?"
    match = re.search(pattern, constraint, re.IGNORECASE)
    if not match:
        return None
    value = float(match.group(1))
    raw_unit = (match.group(2) or "").lower() or None
    if raw_unit and raw_unit in _TIME_UNIT_FACTORS:
        return value * _TIME_UNIT_FACTORS[raw_unit], "time_seconds"
    return value, raw_unit


def detect_conflicts(rationales: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect contradicting numeric bounds among active rationales sharing file+function."""
    by_fn: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in rationales:
        meta = entry.get("metadata") or entry
        status = str(meta.get("status") or "active").strip().lower()
        if status != "active":
            continue
        key = (
            str(meta.get("file") or "").strip().lower(),
            str(meta.get("function") or "").strip(),
        )
        by_fn.setdefault(key, []).append(
            {
                "id": str(meta.get("id") or entry.get("id") or ""),
                "function": key[1],
                "constraint": str(meta.get("constraint") or "").strip(),
            }
        )

    conflicts: list[dict[str, Any]] = []
    for (_, fn_name), group in by_fn.items():
        mins = []
        maxs = []
        for item in group:
            c_text = item["constraint"]
            if not c_text:
                continue
            min_bound = _extract_bound(c_text, "min")
            max_bound = _extract_bound(c_text, "max")
            if min_bound is not None:
                mins.append((item, min_bound))
            if max_bound is not None:
                maxs.append((item, max_bound))

        for min_item, (min_val, min_unit) in mins:
            for max_item, (max_val, max_unit) in maxs:
                if min_item["id"] == max_item["id"]:
                    continue
                if min_unit and max_unit and min_unit != max_unit:
                    continue
                if max_val < min_val:
                    conflicts.append(
                        {
                            "function": fn_name,
                            "min_id": min_item["id"],
                            "min_constraint": min_item["constraint"],
                            "max_id": max_item["id"],
                            "max_constraint": max_item["constraint"],
                            "detail": (
                                f"Contradicting constraints on {fn_name or '(module)'}: "
                                f"'{min_item['constraint']}' vs '{max_item['constraint']}'"
                            ),
                        }
                    )
    return conflicts


def why_rationale(
    backend: MemoryBackend,
    file_path: str,
    stderr: Any = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], int]:
    """Return stored rationales, staleness, related IDs, and conflicts for a file."""
    norm_file = normalize_path(file_path, repo_root=repo_root, check_binary=True)
    evidence = backend.recall(query=norm_file, tags=[f"file:{norm_file}"])
    if not evidence:
        return (
            {
                "file": norm_file,
                "verdict": "NO_RATIONALE",
                "reason": f"No stored rationale for {norm_file}.",
                "stale": False,
                "conflicts": [],
                "related": [],
                "rationales": [],
                "backend": backend.name,
            },
            EXIT_NO_RATIONALE,
        )

    stale = _is_stale(evidence, stderr=stderr)
    conflicts = detect_conflicts(evidence)
    related_ids = sorted(
        {
            rel
            for item in evidence
            for rel in ((item.get("metadata") or {}).get("related") or [])
            if isinstance(rel, str) and rel.strip()
        }
    )

    rationales = []
    for item in evidence:
        meta = item.get("metadata") or {}
        rationales.append(
            {
                "id": str(meta.get("id") or item.get("id") or ""),
                "file": str(meta.get("file") or norm_file),
                "function": str(meta.get("function") or ""),
                "line_range": meta.get("line_range"),
                "reason": str(meta.get("reason") or ""),
                "constraint": str(meta.get("constraint") or ""),
                "source": str(meta.get("source") or ""),
                "author": str(meta.get("author") or ""),
                "review_after": str(meta.get("review_after") or ""),
                "related": meta.get("related") or [],
                "status": str(meta.get("status") or "active"),
            }
        )

    verdict = "CONFLICT" if conflicts else "OK"
    exit_code = EXIT_CONFLICT if conflicts else EXIT_OK
    return (
        {
            "file": norm_file,
            "verdict": verdict,
            "stale": stale,
            "conflicts": conflicts,
            "related": related_ids,
            "rationales": rationales,
            "backend": backend.name,
        },
        exit_code,
    )

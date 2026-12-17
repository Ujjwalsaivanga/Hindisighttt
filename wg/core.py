"""Core orchestration for ingest, check, reevaluate, and verdict parsing."""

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
    truncate_change,
    validate_rationale,
)

EXIT_OK = 0
EXIT_NO_RATIONALE = 2
EXIT_BACKEND_UNAVAILABLE = 3
EXIT_INVALID_INPUT = 4


def _strip_markdown(text: str) -> str:
    cleaned = re.sub(r"[`*>#]+", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _parse_check_verdict(raw_answer: str, stderr: Any = None) -> tuple[str, str]:
    err = stderr or sys.stderr
    cleaned = _strip_markdown(raw_answer)
    upper = cleaned.upper()

    verdict = ""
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


def _is_stale(evidence: list[dict[str, Any]]) -> bool:
    today = dt.datetime.now(dt.timezone.utc).date()
    for item in evidence:
        meta = item.get("metadata") or {}
        review_after = str(meta.get("review_after") or "").strip()
        if not review_after:
            continue
        try:
            review_date = dt.date.fromisoformat(review_after[:10])
            if review_date < today:
                return True
        except ValueError:
            continue
    return False


def load_rationales_file(input_path: Path) -> list[dict[str, str]]:
    """Read and validate rationales JSON from disk."""
    if not input_path.exists():
        raise ValidationError(f"input file not found: {input_path}")
    try:
        raw_text = input_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"invalid JSON in {input_path} at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc

    if isinstance(data, dict):
        if "rationales" not in data or not isinstance(data["rationales"], list):
            raise ValidationError("JSON object must contain a 'rationales' list")
        items = data["rationales"]
    elif isinstance(data, list):
        items = data
    else:
        raise ValidationError("input JSON must be a list or {'rationales': [...]}")

    return [validate_rationale(item, idx) for idx, item in enumerate(items)]


def ingest_rationales(backend: MemoryBackend, rationales: list[dict[str, str]]) -> dict[str, Any]:
    """Ingest rationales into the backend with content-hash deduplication."""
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
            results.append({"file": r["file"], "function": r["function"], "status": "deduped"})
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
        results.append({"file": r["file"], "function": r["function"], "status": status, "id": mem_id})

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
) -> tuple[dict[str, Any], int]:
    """Recall rationale for a file and evaluate whether proposed change is safe."""
    norm_file = normalize_path(file_path)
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
            "stale": _is_stale(evidence),
            "backend": backend.name,
        },
        EXIT_OK,
    )


def reevaluate_rationale(
    backend: MemoryBackend,
    file_path: str,
    fact: str,
    stderr: Any = None,
) -> tuple[dict[str, Any], int]:
    """Re-evaluate whether stored rationales for a file still hold given a new fact."""
    norm_file = normalize_path(file_path)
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

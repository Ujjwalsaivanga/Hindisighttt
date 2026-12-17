#!/usr/bin/env python3
"""WhyGuard CLI: store, recall, and re-evaluate code rationales."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from wg.adapter import BackendUnavailableError, MockBackend, get_backend
from wg.core import (
    EXIT_BACKEND_UNAVAILABLE,
    EXIT_INVALID_INPUT,
    EXIT_NO_RATIONALE,
    EXIT_OK,
    check_change,
    ingest_rationales,
    load_rationales_file,
    reevaluate_rationale,
)
from wg.schema import ValidationError, normalize_path


class _CliArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(EXIT_INVALID_INPUT)


def _print_output(payload: dict[str, Any], as_json: bool, mode: str) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    if mode == "ingest":
        print(
            f"ingested={payload['ingested']} updated={payload['updated']} "
            f"deduped={payload['deduped']} backend={payload['backend']}"
        )
    elif mode == "check":
        print(
            f"[{payload['verdict']}] {payload['file']} "
            f"(stale={payload['stale']}, backend={payload['backend']}): {payload['reason']}"
        )
    elif mode == "reevaluate":
        print(
            f"[{payload['verdict']}] {payload['file']} "
            f"(still_valid={payload['still_valid']}, backend={payload['backend']}): {payload['explanation']}"
        )


def run_selftest() -> int:
    """Run 10 offline deterministic self-tests in an isolated temp directory."""
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store_path = tmp_path / ".whyguard" / "mock_store.json"
        backend = MockBackend(store_path=store_path)

        rationales_file = tmp_path / "rationales.json"
        rationales_file.write_text(
            json.dumps(
                {
                    "rationales": [
                        {
                            "file": "payments/retry.py",
                            "function": "calculate_backoff",
                            "reason": "Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.",
                            "constraint": "Total wait must stay under 30s to avoid checkout timeout.",
                            "source": "INC-4421 postmortem",
                            "author": "jane.doe@example.com",
                            "review_after": "2025-06-01",
                        },
                        {
                            "file": "auth/token_cache.py",
                            "function": "cache_ttl",
                            "reason": "TTL capped at 5 minutes because stale tokens caused 401 storms during the 2024 login outage.",
                            "constraint": "TTL must not exceed 300 seconds.",
                            "source": "auth outage review",
                            "author": "sam.lee@example.com",
                            "review_after": "2026-12-01",
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # 1. ingest 2 rationales -> ingested: 2
        loaded = load_rationales_file(rationales_file)
        res1 = ingest_rationales(backend, loaded)
        if res1.get("ingested") != 2:
            failures.append(f"1: expected ingested=2, got {res1.get('ingested')}")

        # 2. re-ingest same file -> deduped >= 1
        res2 = ingest_rationales(backend, loaded)
        if res2.get("deduped", 0) < 1:
            failures.append(f"2: expected deduped>=1, got {res2.get('deduped')}")

        # 3. check benign change -> SAFE, exit 0
        res3, code3 = check_change(backend, "payments/retry.py", "rename variable for clarity")
        if res3.get("verdict") != "SAFE" or code3 != EXIT_OK:
            failures.append(f"3: expected SAFE/0, got {res3.get('verdict')}/{code3}")

        # 4. check risky change -> RISK, exit 0
        risky_text = "Reduce calculate_backoff max sleep from 30s to 5s and remove the jitter term."
        res4, code4 = check_change(backend, "payments/retry.py", risky_text)
        if res4.get("verdict") != "RISK" or code4 != EXIT_OK:
            failures.append(f"4: expected RISK/0, got {res4.get('verdict')}/{code4}")

        # 5. check unknown file -> NO_RATIONALE, exit 2
        res5, code5 = check_change(backend, "unknown/module.py", "rename variable")
        if res5.get("verdict") != "NO_RATIONALE" or code5 != EXIT_NO_RATIONALE:
            failures.append(f"5: expected NO_RATIONALE/2, got {res5.get('verdict')}/{code5}")

        # 6. reevaluate with migration fact -> OBSOLETE
        res6, code6 = reevaluate_rationale(
            backend,
            "payments/retry.py",
            "Payment gateway migrated to provider with 60s timeout.",
        )
        if res6.get("verdict") != "OBSOLETE" or code6 != EXIT_OK:
            failures.append(f"6: expected OBSOLETE/0, got {res6.get('verdict')}/{code6}")

        # 7. reevaluate with unchanged fact -> STILL_VALID
        res7, code7 = reevaluate_rationale(
            backend,
            "payments/retry.py",
            "The 30s constraint remains unchanged.",
        )
        if res7.get("verdict") != "STILL_VALID" or code7 != EXIT_OK:
            failures.append(f"7: expected STILL_VALID/0, got {res7.get('verdict')}/{code7}")

        # 8. invalid JSON -> ValidationError (CLI exit 4)
        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        try:
            load_rationales_file(bad_json)
            failures.append("8: expected ValidationError for invalid JSON")
        except ValidationError:
            pass

        # 9. path traversal ../../etc/passwd -> ValidationError (CLI exit 4)
        try:
            normalize_path("../../etc/passwd")
            failures.append("9: expected ValidationError for path traversal")
        except ValidationError:
            pass

        # 10. review_after in past -> stale: true
        if res3.get("stale") is not True:
            failures.append(f"10: expected stale=True, got {res3.get('stale')}")

    if failures:
        for f in failures:
            print(f"FAIL {f}", file=sys.stderr)
        print(f"SELFTEST: {10 - len(failures)}/10 PASS")
        return 1

    print("SELFTEST: 10/10 PASS")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = _CliArgumentParser(prog="whyguard.py", description="WhyGuard rationale memory CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Ingest rationales from JSON")
    p_ingest.add_argument("--input", required=True, help="Path to rationales JSON file")
    p_ingest.add_argument("--json", action="store_true", help="Output single JSON object")

    p_check = sub.add_parser("check", help="Check a proposed change against stored rationales")
    p_check.add_argument("--file", required=True, help="Target repo-relative file path")
    group = p_check.add_mutually_exclusive_group(required=True)
    group.add_argument("--change-file", help="Path to proposed change text file")
    group.add_argument("--change", help="Inline proposed change text")
    p_check.add_argument("--json", action="store_true", help="Output single JSON object")

    p_reeval = sub.add_parser("reevaluate", help="Re-evaluate rationale validity given a new fact")
    p_reeval.add_argument("--file", required=True, help="Target repo-relative file path")
    p_reeval.add_argument("--fact", required=True, help="New fact to evaluate against rationale")
    p_reeval.add_argument("--json", action="store_true", help="Output single JSON object")

    sub.add_parser("selftest", help="Run 10 offline self-tests")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "selftest":
        return run_selftest()

    try:
        if args.command == "ingest":
            rationales = load_rationales_file(Path(args.input))
            backend = get_backend()
            payload = ingest_rationales(backend, rationales)
            _print_output(payload, args.json, "ingest")
            return EXIT_OK

        if args.command == "check":
            if args.change_file:
                cf_path = Path(args.change_file)
                if not cf_path.exists():
                    raise ValidationError(f"change file not found: {cf_path}")
                change_text = cf_path.read_text(encoding="utf-8")
            else:
                change_text = args.change or ""

            backend = get_backend()
            payload, code = check_change(backend, args.file, change_text)
            _print_output(payload, args.json, "check")
            return code

        if args.command == "reevaluate":
            backend = get_backend()
            payload, code = reevaluate_rationale(backend, args.file, args.fact)
            _print_output(payload, args.json, "reevaluate")
            return code

    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except BackendUnavailableError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BACKEND_UNAVAILABLE

    return EXIT_INVALID_INPUT


if __name__ == "__main__":
    raise SystemExit(main())

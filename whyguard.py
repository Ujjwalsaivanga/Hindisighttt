#!/usr/bin/env python3
"""WhyGuard CLI: store, recall, re-evaluate, inspect, and serve code rationales."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from wg.adapter import BackendUnavailableError, MockBackend, get_backend
from wg.core import (
    EXIT_BACKEND_UNAVAILABLE,
    EXIT_CONFLICT,
    EXIT_INVALID_INPUT,
    EXIT_NO_RATIONALE,
    EXIT_OK,
    check_all_diff_files,
    check_change,
    check_diff_for_file,
    ingest_rationales,
    load_rationales_file,
    reevaluate_rationale,
    why_rationale,
)
from wg.hooks import install_pre_commit_hook
from wg.schema import ValidationError, normalize_path, read_text_safe
from wg.server import create_server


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
    elif mode == "check-diff":
        print(
            f"[{payload['verdict']}] checked={payload['files_checked']} "
            f"blocked={payload['blocked']} backend={payload['backend']}"
        )
        for item in payload.get("results", []):
            print(f"  - [{item['verdict']}] {item['file']}: {item['reason']}")
    elif mode == "reevaluate":
        print(
            f"[{payload['verdict']}] {payload['file']} "
            f"(still_valid={payload['still_valid']}, backend={payload['backend']}): {payload['explanation']}"
        )
    elif mode == "why":
        print(
            f"[{payload['verdict']}] {payload['file']} "
            f"(stale={payload['stale']}, backend={payload['backend']})"
        )
        for r in payload.get("rationales", []):
            loc = f":{r['line_range'][0]}-{r['line_range'][1]}" if r.get("line_range") else ""
            print(f"  - id={r['id']} fn={r['function'] or '(module)'}{loc} status={r['status']}")
            print(f"    reason: {r['reason']}")
            if r.get("constraint"):
                print(f"    constraint: {r['constraint']}")
            if r.get("source"):
                print(f"    source: {r['source']}")
        if payload.get("related"):
            print(f"  related: {', '.join(payload['related'])}")
        for conflict in payload.get("conflicts", []):
            print(f"  CONFLICT: {conflict['detail']}")


def run_selftest() -> int:
    """Run >=15 offline deterministic self-tests including HTTP API & backend selection."""
    failures: list[str] = []

    def check(label: str, condition: bool, detail: str = "") -> None:
        if not condition:
            failures.append(f"{label}: {detail}" if detail else label)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store_path = tmp_path / ".whyguard" / "store.json"
        backend = MockBackend(store_path=store_path)

        sample_data = {
            "rationales": [
                {
                    "id": "whyguard-calculate_backoff-11111111",
                    "repo": "whyguard",
                    "file": "payments/retry.py",
                    "function": "calculate_backoff",
                    "line_range": [12, 34],
                    "reason": "Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.",
                    "constraint": "Total wait must stay under 30s to avoid checkout timeout.",
                    "source": "INC-4421 postmortem",
                    "author": "jane.doe@example.com",
                    "created_at": "2024-11-04T10:00:00Z",
                    "review_after": "2025-06-01",
                    "related": [],
                    "status": "active",
                },
                {
                    "repo": "whyguard",
                    "file": "auth/token_cache.py",
                    "function": "cache_ttl",
                    "reason": "TTL capped at 5 minutes because stale tokens caused 401 storms during the 2024 login outage.",
                    "constraint": "TTL must not exceed 300 seconds.",
                    "source": "auth outage review",
                    "author": "sam.lee@example.com",
                    "review_after": "2026-12-30",
                    "status": "active",
                },
                {
                    "repo": "whyguard",
                    "file": "orders/idempotency.py",
                    "function": "dedupe_window",
                    "reason": "Avoid duplicate order execution during gateway retries.",
                    "constraint": "Dedupe window must be at least 10 minutes.",
                    "related": ["whyguard-calculate_backoff-11111111"],
                    "status": "active",
                },
                {
                    "repo": "whyguard",
                    "file": "orders/idempotency.py",
                    "function": "dedupe_window",
                    "reason": "Limit memory footprint in the order deduplication cache.",
                    "constraint": "Dedupe window must not exceed 5 minutes.",
                    "status": "active",
                },
            ]
        }
        rationales_file = tmp_path / "rationales.json"
        rationales_file.write_text(
            json.dumps(sample_data, ensure_ascii=False),
            encoding="utf-8",
        )

        # 1. ingest 4 rationales (3 distinct file+fn ingested, 1 same file+fn updated)
        loaded = load_rationales_file(rationales_file)
        res1 = ingest_rationales(backend, loaded)
        check(
            "1_ingest_count",
            res1.get("ingested") == 3 and res1.get("updated") == 1 and res1.get("total") == 4,
            f"got {res1}",
        )

        # 2. re-ingest same file -> deduped
        res2 = ingest_rationales(backend, loaded)
        check("2_dedup", res2.get("deduped") == 4, f"got {res2.get('deduped')}")

        # 3. check benign change -> SAFE, exit 0
        res3, code3 = check_change(backend, "payments/retry.py", "rename variable for clarity")
        check("3_check_safe", res3.get("verdict") == "SAFE" and code3 == EXIT_OK, f"{res3.get('verdict')}/{code3}")

        # 4. check risky change -> RISK, exit 0
        risky_text = "Reduce calculate_backoff max sleep from 30s to 5s and remove the jitter term."
        res4, code4 = check_change(backend, "payments/retry.py", risky_text)
        check("4_check_risk", res4.get("verdict") == "RISK" and code4 == EXIT_OK, f"{res4.get('verdict')}/{code4}")

        # 5. check unknown file -> NO_RATIONALE, exit 2
        res5, code5 = check_change(backend, "unknown/module.py", "rename variable")
        check(
            "5_no_rationale",
            res5.get("verdict") == "NO_RATIONALE" and code5 == EXIT_NO_RATIONALE,
            f"{res5.get('verdict')}/{code5}",
        )

        # 6. reevaluate with migration fact -> OBSOLETE
        res6, code6 = reevaluate_rationale(
            backend,
            "payments/retry.py",
            "Payment gateway migrated to provider with 60s timeout.",
        )
        check("6_reeval_obsolete", res6.get("verdict") == "OBSOLETE" and code6 == EXIT_OK, f"{res6.get('verdict')}/{code6}")

        # 7. reevaluate with unchanged fact -> STILL_VALID
        res7, code7 = reevaluate_rationale(
            backend,
            "payments/retry.py",
            "The 30s constraint remains unchanged.",
        )
        check("7_reeval_valid", res7.get("verdict") == "STILL_VALID" and code7 == EXIT_OK, f"{res7.get('verdict')}/{code7}")

        # 8. invalid JSON -> ValidationError
        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{not valid json", encoding="utf-8")
        json_failed = False
        try:
            load_rationales_file(bad_json)
        except ValidationError:
            json_failed = True
        check("8_invalid_json", json_failed, "expected ValidationError")

        # 9. path traversal ../../etc/passwd -> ValidationError
        traversal_failed = False
        try:
            normalize_path("../../etc/passwd")
        except ValidationError:
            traversal_failed = True
        check("9_path_traversal", traversal_failed, "expected ValidationError")

        # 10. review_after in past -> stale: true
        check("10_stale_past", res3.get("stale") is True, f"got {res3.get('stale')}")

        # 11. missing related id -> ValidationError
        bad_related = tmp_path / "bad_related.json"
        bad_related.write_text(
            json.dumps([{"file": "a/b.py", "reason": "test", "related": ["missing-id-999"]}]),
            encoding="utf-8",
        )
        rel_failed = False
        try:
            ingest_rationales(backend, load_rationales_file(bad_related))
        except ValidationError:
            rel_failed = True
        check("11_missing_related", rel_failed, "expected ValidationError for missing related id")

        # 12. conflict detection in why -> CONFLICT, exit 5
        why_res, why_code = why_rationale(backend, "orders/idempotency.py")
        check(
            "12_why_conflict",
            why_res.get("verdict") == "CONFLICT" and why_code == EXIT_CONFLICT,
            f"{why_res.get('verdict')}/{why_code}",
        )

        # 13. diff-file filtering only evaluates target file
        diff_text = (
            "diff --git a/other/file.py b/other/file.py\n"
            "--- a/other/file.py\n"
            "+++ b/other/file.py\n"
            "@@ -1 +1 @@\n"
            "-remove_all()\n"
            "+pass\n"
            "diff --git a/payments/retry.py b/payments/retry.py\n"
            "--- a/payments/retry.py\n"
            "+++ b/payments/retry.py\n"
            "@@ -10 +10 @@\n"
            "-# old comment\n"
            "+# rename variable comment\n"
        )
        diff_res, diff_code = check_diff_for_file(backend, "payments/retry.py", diff_text)
        check(
            "13_diff_file_scoped",
            diff_res.get("verdict") == "SAFE" and diff_code == EXIT_OK,
            f"{diff_res.get('verdict')}/{diff_code}",
        )

        # 14. mock vs auto backend selection check
        b_mock = get_backend("mock", store_path=store_path)
        import io

        auto_err = io.StringIO()
        b_auto = get_backend("auto", store_path=store_path, stderr=auto_err)
        check(
            "14_backend_mock_vs_auto",
            b_mock.name == "mock" and b_auto.name == "mock" and "backend=mock" in auto_err.getvalue(),
            f"mock={b_mock.name}, auto={b_auto.name}, err={auto_err.getvalue()!r}",
        )

        # 15. HTTP API round-trip (/health, /check)
        server = create_server("127.0.0.1", 0, backend_choice="mock", store_path=store_path, quiet=True)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
                health_json = json.loads(resp.read().decode("utf-8"))
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/check",
                data=json.dumps({"file": "payments/retry.py", "change": "reduce max sleep"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2) as resp:
                check_json = json.loads(resp.read().decode("utf-8"))
            check(
                "15_http_roundtrip",
                health_json.get("status") == "ok" and check_json.get("verdict") == "RISK",
                f"health={health_json}, check={check_json.get('verdict')}",
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    total = 15
    if failures:
        for f in failures:
            print(f"FAIL {f}", file=sys.stderr)
        print(f"SELFTEST: {total - len(failures)}/{total} PASS")
        return 1

    print(f"SELFTEST: {total}/{total} PASS")
    return EXIT_OK


def _add_backend_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--backend",
        choices=["auto", "mock", "hindsight"],
        default=None,
        help="Memory backend selection (default: WHYGUARD_BACKEND or auto)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = _CliArgumentParser(prog="whyguard.py", description="WhyGuard rationale memory CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Ingest rationales from JSON")
    p_ingest.add_argument("--input", required=True, help="Path to rationales JSON file")
    p_ingest.add_argument("--json", action="store_true", help="Output single JSON object")
    _add_backend_arg(p_ingest)

    p_check = sub.add_parser("check", help="Check a proposed change against stored rationales")
    p_check.add_argument("--file", required=True, help="Target repo-relative file path")
    group = p_check.add_mutually_exclusive_group(required=True)
    group.add_argument("--change-file", help="Path to proposed change text file")
    group.add_argument("--change", help="Inline proposed change text")
    group.add_argument("--diff-file", help="Path to unified diff file")
    p_check.add_argument("--json", action="store_true", help="Output single JSON object")
    _add_backend_arg(p_check)

    p_cdiff = sub.add_parser("check-diff", help="Check all files touched in a unified diff")
    p_cdiff.add_argument("--diff-file", required=True, help="Path to unified diff file")
    p_cdiff.add_argument("--json", action="store_true", help="Output single JSON object")
    _add_backend_arg(p_cdiff)

    p_reeval = sub.add_parser("reevaluate", help="Re-evaluate rationale validity given a new fact")
    p_reeval.add_argument("--file", required=True, help="Target repo-relative file path")
    p_reeval.add_argument("--fact", required=True, help="New fact to evaluate against rationale")
    p_reeval.add_argument("--json", action="store_true", help="Output single JSON object")
    _add_backend_arg(p_reeval)

    p_why = sub.add_parser("why", help="Inspect stored rationales, staleness, and conflicts for a file")
    p_why.add_argument("target_file", nargs="?", help="Target repo-relative file path")
    p_why.add_argument("--file", dest="flag_file", help="Target repo-relative file path")
    p_why.add_argument("--json", action="store_true", help="Output single JSON object")
    _add_backend_arg(p_why)

    p_hook = sub.add_parser("install-hook", help="Install idempotent git pre-commit hook")
    _add_backend_arg(p_hook)

    p_serve = sub.add_parser("serve", help="Run WhyGuard HTTP JSON API server")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_serve.add_argument("--json", action="store_true", help="Output startup status JSON")
    _add_backend_arg(p_serve)

    p_self = sub.add_parser("selftest", help="Run offline deterministic self-tests")
    _add_backend_arg(p_self)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "selftest":
        return run_selftest()

    try:
        if args.command == "install-hook":
            hook_path, changed = install_pre_commit_hook()
            try:
                display_path = hook_path.relative_to(Path.cwd().resolve())
            except ValueError:
                display_path = hook_path
            state = "installed" if changed else "already installed"
            print(f"Pre-commit hook {state}: {display_path}")
            return EXIT_OK

        if args.command == "serve":
            backend = get_backend(backend_choice=args.backend)
            server = create_server(host=args.host, port=args.port, backend_choice=args.backend)
            if args.json:
                print(
                    json.dumps(
                        {
                            "status": "listening",
                            "host": args.host,
                            "port": server.server_address[1],
                            "backend": backend.name,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
            else:
                print(
                    f"WhyGuard HTTP API listening on http://{args.host}:{server.server_address[1]} "
                    f"(backend={backend.name})",
                    flush=True,
                )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return EXIT_OK

        if args.command == "ingest":
            rationales = load_rationales_file(Path(args.input))
            backend = get_backend(backend_choice=args.backend)
            payload = ingest_rationales(backend, rationales)
            _print_output(payload, args.json, "ingest")
            return EXIT_OK

        if args.command == "check":
            backend = get_backend(backend_choice=args.backend)
            if args.diff_file:
                diff_text = read_text_safe(Path(args.diff_file))
                payload, code = check_diff_for_file(backend, args.file, diff_text)
            elif args.change_file:
                change_text = read_text_safe(Path(args.change_file))
                payload, code = check_change(backend, args.file, change_text)
            else:
                payload, code = check_change(backend, args.file, args.change or "")
            _print_output(payload, args.json, "check")
            return code

        if args.command == "check-diff":
            backend = get_backend(backend_choice=args.backend)
            diff_text = read_text_safe(Path(args.diff_file))
            payload, code = check_all_diff_files(backend, diff_text)
            _print_output(payload, args.json, "check-diff")
            return code

        if args.command == "reevaluate":
            backend = get_backend(backend_choice=args.backend)
            payload, code = reevaluate_rationale(backend, args.file, args.fact)
            _print_output(payload, args.json, "reevaluate")
            return code

        if args.command == "why":
            file_arg = args.flag_file if args.flag_file is not None else (args.target_file or "")
            backend = get_backend(backend_choice=args.backend)
            payload, code = why_rationale(backend, file_arg)
            _print_output(payload, args.json, "why")
            return code

    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INVALID_INPUT
    except (BackendUnavailableError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BACKEND_UNAVAILABLE

    return EXIT_INVALID_INPUT


if __name__ == "__main__":
    raise SystemExit(main())

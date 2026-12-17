"""Unit tests for schema normalization, store recovery, concurrency, verdict parsing, diffing, and hooks."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from wg.adapter import MockBackend
from wg.core import (
    EXIT_CONFLICT,
    EXIT_OK,
    _is_stale,
    _parse_check_verdict,
    _parse_reevaluate_verdict,
    check_diff_for_file,
    ingest_rationales,
    why_rationale,
)
from wg.hooks import install_pre_commit_hook
from wg.schema import (
    ValidationError,
    normalize_path,
    normalize_tags,
    read_text_safe,
    truncate_change,
    validate_rationale,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = [sys.executable, str(REPO_ROOT / "whyguard.py")]


class TestWhyGuardUnit(unittest.TestCase):
    def test_path_normalization_and_symlinks(self) -> None:
        self.assertEqual(normalize_path("./payments/retry.py"), "payments/retry.py")
        self.assertEqual(normalize_path(r"Payments\Retry.py"), "payments/retry.py")
        self.assertEqual(normalize_path("payments/../payments/retry.py"), "payments/retry.py")

        with self.assertRaises(ValidationError):
            normalize_path("")
        with self.assertRaises(ValidationError):
            normalize_path("/etc/passwd")
        with self.assertRaises(ValidationError):
            normalize_path("../../etc/passwd")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "payments" / "retry.py"
            target.parent.mkdir(parents=True)
            target.write_text("# ok\n", encoding="utf-8")

            link_in = root / "payments" / "alias.py"
            link_in.symlink_to(target)
            self.assertEqual(normalize_path("payments/alias.py", repo_root=root), "payments/retry.py")

            outside = Path(tmp).parent / "outside_target.txt"
            link_out = root / "payments" / "escape.py"
            link_out.symlink_to(outside)
            with self.assertRaises(ValidationError):
                normalize_path("payments/escape.py", repo_root=root)

    def test_binary_file_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_file = Path(tmp) / "blob.bin"
            bin_file.write_bytes(b"\x00\x01\x02\xff")
            with self.assertRaises(ValidationError) as ctx:
                read_text_safe(bin_file)
            self.assertIn("binary file not supported", str(ctx.exception))

    def test_dedup_id_stability_and_related(self) -> None:
        r1 = validate_rationale({"file": "payments/retry.py", "function": "backoff", "reason": "Keep under 30s"})
        r2 = validate_rationale({"file": "./Payments/Retry.py", "function": "backoff", "reason": "Keep under 30s"})
        self.assertEqual(r1["id"], r2["id"])

        with tempfile.TemporaryDirectory() as tmp:
            backend = MockBackend(store_path=Path(tmp) / ".whyguard" / "store.json")
            first = ingest_rationales(backend, [r1])
            second = ingest_rationales(backend, [r2])
            self.assertEqual(first["ingested"], 1)
            self.assertEqual(second["deduped"], 1)

            r3 = validate_rationale(
                {
                    "file": "payments/retry.py",
                    "function": "backoff",
                    "reason": "Keep under 20s",
                    "related": [r1["id"]],
                }
            )
            third = ingest_rationales(backend, [r3])
            self.assertEqual(third["updated"], 1)

            r_bad = validate_rationale(
                {"file": "orders/pay.py", "reason": "Check", "related": ["missing-id-000"]}
            )
            with self.assertRaises(ValidationError):
                ingest_rationales(backend, [r_bad])

    def test_verdict_parser_six_cases(self) -> None:
        err = io.StringIO()
        self.assertEqual(_parse_check_verdict("**SAFE TO CHANGE**: benign rename", stderr=err)[0], "SAFE")
        self.assertEqual(_parse_check_verdict("RISK: breaks 30s limit", stderr=err)[0], "RISK")
        self.assertEqual(_parse_check_verdict("RE-EVALUATE: unclear change", stderr=err)[0], "RE_EVALUATE")
        self.assertEqual(_parse_check_verdict("Unstructured prose answer", stderr=err)[0], "RE_EVALUATE")
        self.assertIn("Unstructured prose answer", err.getvalue())
        self.assertEqual(_parse_reevaluate_verdict("STILL_VALID: unchanged", stderr=err)[0], "STILL_VALID")
        self.assertEqual(_parse_reevaluate_verdict("OBSOLETE: migrated away", stderr=err)[0], "OBSOLETE")
        self.assertEqual(_parse_reevaluate_verdict("No verdict keyword here", stderr=err)[0], "UNCERTAIN")

    def test_staleness_date_parsing(self) -> None:
        err = io.StringIO()
        self.assertTrue(_is_stale([{"metadata": {"review_after": "2020-01-01"}}], stderr=err))
        self.assertFalse(_is_stale([{"metadata": {"review_after": "2099-01-01"}}], stderr=err))
        self.assertFalse(_is_stale([{"metadata": {"review_after": "not-a-date"}}], stderr=err))
        self.assertIn("malformed review_after date", err.getvalue())

    def test_corrupt_store_backup_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store_path = Path(tmp) / ".whyguard" / "store.json"
            store_path.parent.mkdir(parents=True)
            store_path.write_text("{corrupt json", encoding="utf-8")

            err = io.StringIO()
            backend = MockBackend(store_path=store_path, stderr=err)
            items = backend.recall("payments", ["file:payments/retry.py"])
            self.assertEqual(items, [])
            self.assertIn("corrupt store backed up", err.getvalue())
            backups = list(store_path.parent.glob("store.corrupt-*.json"))
            self.assertEqual(len(backups), 1)

    def test_concurrent_ingest_processes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            in1 = tmp_path / "r1.json"
            in2 = tmp_path / "r2.json"
            in1.write_text(json.dumps([{"file": "a/one.py", "function": "f1", "reason": "Reason one"}]), encoding="utf-8")
            in2.write_text(json.dumps([{"file": "b/two.py", "function": "f2", "reason": "Reason two"}]), encoding="utf-8")

            p1 = subprocess.Popen(
                [*CLI, "ingest", "--backend", "mock", "--input", str(in1), "--json"],
                cwd=tmp_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            p2 = subprocess.Popen(
                [*CLI, "ingest", "--backend", "mock", "--input", str(in2), "--json"],
                cwd=tmp_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            out1, err1 = p1.communicate(timeout=10)
            out2, err2 = p2.communicate(timeout=10)
            self.assertEqual(p1.returncode, 0, msg=err1 + out1)
            self.assertEqual(p2.returncode, 0, msg=err2 + out2)

            store_data = json.loads((tmp_path / ".whyguard" / "store.json").read_text(encoding="utf-8"))
            files = {entry["metadata"]["file"] for entry in store_data["items"]}
            self.assertEqual(files, {"a/one.py", "b/two.py"})

    def test_conflict_and_diff_scoping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = MockBackend(store_path=Path(tmp) / ".whyguard" / "store.json")
            r1 = validate_rationale(
                {
                    "file": "orders/idempotency.py",
                    "function": "dedupe_window",
                    "reason": "Avoid duplicate charges",
                    "constraint": "Dedupe window must be at least 10 minutes.",
                }
            )
            r2 = validate_rationale(
                {
                    "file": "orders/idempotency.py",
                    "function": "dedupe_window",
                    "reason": "Bound cache size",
                    "constraint": "Dedupe window must not exceed 5 minutes.",
                }
            )
            ingest_rationales(backend, [r1, r2])
            res, code = why_rationale(backend, "orders/idempotency.py")
            self.assertEqual(code, EXIT_CONFLICT)
            self.assertEqual(res["verdict"], "CONFLICT")
            self.assertEqual(len(res["conflicts"]), 1)

            diff_text = (
                "diff --git a/other/ignore.py b/other/ignore.py\n"
                "--- a/other/ignore.py\n+++ b/other/ignore.py\n"
                "@@ -1 +1 @@\n-remove_everything()\n+pass\n"
                "diff --git a/orders/idempotency.py b/orders/idempotency.py\n"
                "--- a/orders/idempotency.py\n+++ b/orders/idempotency.py\n"
                "@@ -1 +1 @@\n-# old comment\n+# rename local variable\n"
            )
            d_res, d_code = check_diff_for_file(backend, "orders/idempotency.py", diff_text)
            self.assertEqual(d_code, EXIT_OK)
            self.assertEqual(d_res["verdict"], "SAFE")

    def test_hook_install_block_and_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)

            hook1, changed1 = install_pre_commit_hook(repo_root=repo)
            hook2, changed2 = install_pre_commit_hook(repo_root=repo)
            self.assertTrue(changed1)
            self.assertFalse(changed2)
            self.assertTrue(hook1.exists())

            pay_dir = repo / "payments"
            pay_dir.mkdir()
            retry_file = pay_dir / "retry.py"
            retry_file.write_text("def calculate_backoff():\n    return 30\n", encoding="utf-8")
            subprocess.run(["git", "add", "payments/retry.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "--no-verify", "-m", "initial"], cwd=repo, check=True, capture_output=True)

            r_file = repo / "rat.json"
            r_file.write_text(
                json.dumps(
                    [
                        {
                            "file": "payments/retry.py",
                            "function": "calculate_backoff",
                            "reason": "Avoid gateway overload",
                            "constraint": "Total wait must stay under 30s.",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            subprocess.run([*CLI, "ingest", "--backend", "mock", "--input", str(r_file)], cwd=repo, check=True, capture_output=True)
            env = os.environ.copy()
            env["WHYGUARD_CLI"] = str(REPO_ROOT / "whyguard.py")
            env["WHYGUARD_BACKEND"] = "mock"

            # Benign change should be allowed by the pre-commit hook
            retry_file.write_text("def calculate_backoff():\n    # rename local variable\n    return 30\n", encoding="utf-8")
            subprocess.run(["git", "add", "payments/retry.py"], cwd=repo, check=True)
            safe_commit = subprocess.run(
                ["git", "commit", "-m", "benign comment"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(safe_commit.returncode, 0, msg=safe_commit.stderr + safe_commit.stdout)

            # Risky change should be blocked by the pre-commit hook with exit 5
            retry_file.write_text("def calculate_backoff():\n    # reduce timeout\n    return 5\n", encoding="utf-8")
            subprocess.run(["git", "add", "payments/retry.py"], cwd=repo, check=True)

            hook_proc = subprocess.run(
                [str(hook1)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(hook_proc.returncode, EXIT_CONFLICT)
            self.assertIn("WHYGUARD_SKIP=1", hook_proc.stderr)
            self.assertIn("payments/retry.py", hook_proc.stdout)

            # Verify WHYGUARD_SKIP=1 bypasses cleanly
            skip_env = env.copy()
            skip_env["WHYGUARD_SKIP"] = "1"
            commit_proc = subprocess.run(
                ["git", "commit", "-m", "bypass test"],
                cwd=repo,
                env=skip_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(commit_proc.returncode, 0, msg=commit_proc.stderr + commit_proc.stdout)

    def test_tags_and_truncation(self) -> None:
        self.assertEqual(normalize_tags(["  Repo:A ", "repo:a", "FN:x"]), ["repo:a", "fn:x"])
        self.assertTrue(truncate_change("x" * 8010).endswith("[truncated]"))


if __name__ == "__main__":
    unittest.main()

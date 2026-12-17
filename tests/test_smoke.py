"""Smoke and edge-case tests for WhyGuard."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from wg.adapter import MockBackend
from wg.core import check_change, ingest_rationales
from wg.schema import normalize_path, normalize_tags, truncate_change, validate_rationale

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = [sys.executable, str(REPO_ROOT / "whyguard.py")]


class TestWhyGuardSmoke(unittest.TestCase):
    def test_selftest_passes(self) -> None:
        proc = subprocess.run(
            [*CLI, "selftest"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertIn("SELFTEST: 10/10 PASS", proc.stdout)

    def test_edge_cases_cli_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Empty --file -> exit 4
            p_empty = subprocess.run(
                [*CLI, "check", "--file", "   ", "--change", "typo fix"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_empty.returncode, 4)
            self.assertIn("file is required", p_empty.stderr)

            # Missing sample_input file -> exit 4
            p_missing = subprocess.run(
                [*CLI, "ingest", "--input", "does_not_exist.json"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_missing.returncode, 4)
            self.assertIn("does_not_exist.json", p_missing.stderr)

            # Unknown args -> exit 4
            p_unknown = subprocess.run(
                [*CLI, "unknowncmd"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_unknown.returncode, 4)

            # Explicit hindsight mode when unavailable -> exit 3
            env = os.environ.copy()
            env["WHYGUARD_MODE"] = "hindsight"
            env.pop("WHYGUARD_ALLOW_FALLBACK", None)
            p_hs = subprocess.run(
                [*CLI, "check", "--file", "payments/retry.py", "--change", "typo"],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_hs.returncode, 3)

    def test_schema_edge_cases(self) -> None:
        # Path normalization & traversal rejection
        self.assertEqual(normalize_path(r".\Payments\Retry.py"), "payments/retry.py")
        with self.assertRaises(Exception):
            normalize_path("/etc/passwd")

        # Missing required fields
        with self.assertRaises(Exception):
            validate_rationale({"function": "foo"})

        # Tag normalization
        self.assertEqual(
            normalize_tags(["  Repo:WhyGuard ", "repo:whyguard", "FN:Foo "]),
            ["repo:whyguard", "fn:foo"],
        )

        # Change truncation (>8000 chars)
        long_text = "a" * 8050
        truncated = truncate_change(long_text)
        self.assertTrue(truncated.endswith("[truncated]"))
        self.assertEqual(len(truncated), 8000 + len("[truncated]"))

    def test_utf8_and_updated_ingest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".whyguard" / "mock_store.json"
            backend = MockBackend(store_path=store)
            r1 = validate_rationale(
                {
                    "file": "payments/retry.py",
                    "function": "calculate_backoff",
                    "reason": "Prevent overload ⚠️ during peak traffic.",
                    "constraint": "Stay under 30s.",
                }
            )
            out1 = ingest_rationales(backend, [r1])
            self.assertEqual(out1["ingested"], 1)

            r2 = validate_rationale(
                {
                    "file": "payments/retry.py",
                    "function": "calculate_backoff",
                    "reason": "Prevent overload ⚠️ during peak traffic (updated).",
                    "constraint": "Stay under 25s.",
                }
            )
            out2 = ingest_rationales(backend, [r2])
            self.assertEqual(out2["updated"], 1)

            res, code = check_change(backend, "payments/retry.py", "reduce wait")
            self.assertEqual(code, 0)
            self.assertEqual(res["verdict"], "RISK")
            dumped = json.dumps(res, ensure_ascii=False)
            self.assertIn("⚠️", dumped)


if __name__ == "__main__":
    unittest.main()

"""Smoke tests running `whyguard.py selftest` and backend/CLI edge cases."""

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
from wg.schema import validate_rationale

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = [sys.executable, str(REPO_ROOT / "whyguard.py")]


class TestWhyGuardSmoke(unittest.TestCase):
    def test_selftest_passes(self) -> None:
        proc = subprocess.run(
            [*CLI, "selftest", "--backend", "mock"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertIn("SELFTEST:", proc.stdout)
        self.assertIn("PASS", proc.stdout)

    def test_backend_selection_and_cli_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_empty = subprocess.run(
                [*CLI, "check", "--backend", "mock", "--file", "   ", "--change", "typo fix"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_empty.returncode, 4)
            self.assertIn("file is required", p_empty.stderr)

            p_unknown = subprocess.run(
                [*CLI, "unknowncmd"],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_unknown.returncode, 4)

            # Explicit hindsight backend without key/server -> exit 3 with clear error
            env = os.environ.copy()
            env.pop("HINDSIGHT_API_KEY", None)
            env.pop("HINDSIGHT_API_LLM_API_KEY", None)
            env.pop("WHYGUARD_ALLOW_FALLBACK", None)
            p_hs = subprocess.run(
                [*CLI, "check", "--backend", "hindsight", "--file", "payments/retry.py", "--change", "typo"],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_hs.returncode, 3)
            self.assertIn("HINDSIGHT_API_LLM_API_KEY", p_hs.stderr)

            # Explicit hindsight backend with key set against unreachable port -> exit 3
            env_srv = env.copy()
            env_srv["HINDSIGHT_API_LLM_API_KEY"] = "test-placeholder-key"
            env_srv["HINDSIGHT_BASE_URL"] = "http://127.0.0.1:1"
            p_hs2 = subprocess.run(
                [*CLI, "check", "--backend", "hindsight", "--file", "payments/retry.py", "--change", "typo"],
                cwd=tmp,
                env=env_srv,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_hs2.returncode, 3)
            self.assertIn("cannot reach Hindsight", p_hs2.stderr)

    def test_utf8_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = MockBackend(store_path=Path(tmp) / ".whyguard" / "store.json")
            r = validate_rationale(
                {
                    "file": "payments/retry.py",
                    "function": "calculate_backoff",
                    "reason": "Prevent overload ⚠️ during peak traffic.",
                    "constraint": "Stay under 30s.",
                }
            )
            ingest_rationales(backend, [r])
            res, code = check_change(backend, "payments/retry.py", "reduce wait")
            self.assertEqual(code, 0)
            self.assertEqual(res["verdict"], "RISK")
            self.assertIn("⚠️", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()

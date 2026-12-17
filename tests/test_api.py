"""HTTP JSON API round-trip tests against `whyguard.py serve` subprocess."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = [sys.executable, str(REPO_ROOT / "whyguard.py")]


def _http_json(url: str, method: str = "GET", body: bytes | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        finally:
            exc.close()


class TestWhyGuardHTTPAPI(unittest.TestCase):
    def test_http_api_lifecycle_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.Popen(
                [*CLI, "serve", "--host", "127.0.0.1", "--port", "0", "--backend", "mock", "--json"],
                cwd=tmp,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                assert proc.stdout is not None
                startup_line = proc.stdout.readline()
                self.assertTrue(startup_line, msg="server failed to emit startup JSON")
                startup = json.loads(startup_line)
                port = startup["port"]
                base = f"http://127.0.0.1:{port}"

                # 1. GET /health -> 200
                code, health = _http_json(f"{base}/health")
                self.assertEqual(code, 200)
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["backend"], "mock")

                # 1b. GET / HTML dashboard -> 200
                with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    html_body = resp.read().decode("utf-8")
                self.assertIn("WhyGuard", html_body)

                # 2. POST /ingest -> 200
                sample = (REPO_ROOT / "sample_input" / "rationales.json").read_bytes()
                code, ingested = _http_json(f"{base}/ingest", method="POST", body=sample)
                self.assertEqual(code, 200)
                self.assertEqual(ingested["ingested"], 3)
                self.assertEqual(ingested["updated"], 1)
                self.assertEqual(ingested["total"], 4)
                self.assertEqual(ingested["backend"], "mock")

                # 3. POST /check (RISK) -> 200
                code, chk = _http_json(
                    f"{base}/check",
                    method="POST",
                    body=json.dumps({"file": "payments/retry.py", "change": "reduce backoff"}).encode("utf-8"),
                )
                self.assertEqual(code, 200)
                self.assertEqual(chk["verdict"], "RISK")
                self.assertTrue(chk["stale"])
                self.assertEqual(chk["backend"], "mock")

                # 4. POST /reevaluate -> 200
                code, reev = _http_json(
                    f"{base}/reevaluate",
                    method="POST",
                    body=json.dumps(
                        {"file": "payments/retry.py", "fact": "Gateway migrated to 60s timeout."}
                    ).encode("utf-8"),
                )
                self.assertEqual(code, 200)
                self.assertEqual(reev["verdict"], "OBSOLETE")
                self.assertFalse(reev["still_valid"])

                # 5. GET /why on conflict pair -> 409
                code, why_res = _http_json(f"{base}/why?file=orders/idempotency.py")
                self.assertEqual(code, 409)
                self.assertEqual(why_res["verdict"], "CONFLICT")

                # 6. Malformed JSON -> 400
                code, bad_res = _http_json(f"{base}/check", method="POST", body=b"{bad json")
                self.assertEqual(code, 400)
                self.assertIn("error", bad_res)

                # 7. Unknown route -> 404
                code, nf_res = _http_json(f"{base}/nonexistent")
                self.assertEqual(code, 404)
                self.assertIn("error", nf_res)
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


if __name__ == "__main__":
    unittest.main()

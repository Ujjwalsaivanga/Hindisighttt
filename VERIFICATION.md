# WhyGuard v2 Verification Report

## Hindsight Environment Status
- `hindsight-client==1.3.2` installed and verified (`NOTES_hindsight_api.md`).
- `DEGRADED: hindsight-api server CLI is not installed in the local environment (which hindsight-api exited 1), and no live Hindsight server or HINDSIGHT_API_LLM_API_KEY is active in this offline verification environment. --backend auto cleanly falls back to MockBackend with a stderr note, and --backend hindsight fails fast with exit 3.`

## Command Verification Matrix

| Command | Exit | First Line of Output |
|---|---|---|
| `python3 whyguard.py ingest --backend mock --input sample_input/rationales.json --json` | `0` | `{` (`"ingested": 3, "updated": 1, "deduped": 0, "total": 4, "backend": "mock"`) |
| `python3 whyguard.py ingest --backend mock --input sample_input/rationales.json` | `0` | `ingested=0 updated=0 deduped=4 backend=mock` |
| `python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/benign_change.txt` | `0` | `[SAFE] payments/retry.py (stale=True, backend=mock): Proposed change appears benign and does not affect stored constraints.` |
| `python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/proposed_change.txt` | `0` | `[RISK] payments/retry.py (stale=True, backend=mock): Proposed change may violate the stored constraint on this code.` |
| `python3 whyguard.py check --backend mock --file payments/retry.py --diff-file sample_input/diff.patch` | `0` | `[RISK] payments/retry.py (stale=True, backend=mock): Proposed change may violate the stored constraint on this code.` |
| `python3 whyguard.py check --backend mock --file unknown/missing.py --change "rename" --json` | `2` | `{` (`"verdict": "NO_RATIONALE"`) |
| `python3 whyguard.py reevaluate --backend mock --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout."` | `0` | `[OBSOLETE] payments/retry.py (still_valid=False, backend=mock): New fact indicates the original constraint or dependency no longer applies.` |
| `python3 whyguard.py reevaluate --backend mock --file payments/retry.py --fact "The 30s constraint remains unchanged." --json` | `0` | `{` (`"verdict": "STILL_VALID"`) |
| `python3 whyguard.py why --backend mock payments/retry.py` | `0` | `[OK] payments/retry.py (stale=True, backend=mock)` |
| `python3 whyguard.py why --backend mock orders/idempotency.py` | `5` | `[CONFLICT] orders/idempotency.py (stale=False, backend=mock)` |
| `python3 whyguard.py check-diff --backend mock --diff-file sample_input/diff.patch` | `5` | `[BLOCK] checked=2 blocked=True backend=mock` |
| `python3 whyguard.py check --backend auto --file payments/retry.py --change-file sample_input/benign_change.txt` | `0` | `backend=mock (hindsight unavailable: missing environment variable HINDSIGHT_API_LLM_API_KEY)` |
| `python3 whyguard.py check --backend hindsight --file payments/retry.py --change-file sample_input/benign_change.txt` | `3` | `error: Hindsight backend unavailable: missing environment variable HINDSIGHT_API_LLM_API_KEY` |
| `python3 whyguard.py install-hook` (1st run) | `0` | `Pre-commit hook installed: .git/hooks/pre-commit` |
| `python3 whyguard.py install-hook` (2nd run) | `0` | `Pre-commit hook already installed: .git/hooks/pre-commit` |
| `python3 whyguard.py serve --backend mock --port 8765` (+ `GET /health`) | `0` | `WhyGuard HTTP API listening on http://127.0.0.1:8765 (backend=mock)` |
| `python3 whyguard.py selftest --backend mock` | `0` | `SELFTEST: 15/15 PASS` |
| `python3 -m unittest discover -s tests -v` | `0` | `Ran 14 tests in 2.915s — OK` |
| `bash demo/demo_script.sh` | `0` | `{"ingested": 0, ...}` through `SELFTEST: 15/15 PASS` |

## Definition of Done Checklist

1. `PLAN.md`, `NOTES_hindsight_api.md`, `VERIFICATION.md` exist and are committed: **PASS**
2. Baseline v1 `selftest` assertions still pass (no regression): **PASS**
3. `python3 whyguard.py selftest` prints `SELFTEST: N/N PASS` with N >= 15 (`15/15 PASS`): **PASS**
4. `python3 -m unittest discover -s tests -v` passes offline, >= 20 assertions total (14 test cases, >40 assertions): **PASS**
5. `ingest`, `check` (safe + risk + no-rationale), `reevaluate` (obsolete + still-valid), `why`, `serve` all run with `--json` where applicable: **PASS**
6. `--backend mock`, `--backend auto`, `--backend hindsight` each behave per Section 4: **PASS**
7. HTTP API: `/health` 200, `/ingest` 200, `/check` 200, malformed body 400, unknown route 404: **PASS**
8. `check-diff` / `check --diff-file` on `sample_input/diff.patch` evaluates target file: **PASS**
9. `install-hook` is idempotent; RISK commit blocked with exit 5; `WHYGUARD_SKIP=1` bypasses: **PASS**
10. Conflict pair in sample data produces `CONFLICT` in `why`: **PASS**
11. Stale rationale produces `stale: true`; malformed date warns and does not crash: **PASS**
12. Corrupt store is backed up and rebuilt, warning on stderr: **PASS**
13. `sample_output/*.json` are real captured outputs from the final code: **PASS**
14. No secrets, no `.env`, no absolute paths, no TODO in shipped paths, no prohibited wording: **PASS**
15. README has all 13 sections with real output and mock-vs-Hindsight matrix: **PASS**
16. `git status` clean after commit; `.whyguard/` and `.env` ignored: **PASS**

# MASTER_V2.md — WhyGuard v2 Build Contract (extend existing repo)

## 0. Operating mode
You are an autonomous coding agent running with high reasoning effort. Execute this file end to end in ONE pass, targeting 90 minutes total.
- Inspect the existing repository FIRST (`git log --oneline -5`, `git status`, read `README.md`, `wg/adapter.py`, `wg/core.py`, `tests/test_smoke.py`). v1 is already committed and `selftest` passes. You are EXTENDING it, not rebuilding it. Never regress a passing test.
- Do NOT ask clarifying questions. Record every assumption in `PLAN.md`.
- Use the extra thinking budget in two places ONLY: **Phase 0** (plan) and **Phase 6** (verification). Do not wander mid-build. Timebox every phase and move on when the box expires.
- If a dependency cannot be installed, degrade gracefully and record it in `VERIFICATION.md` as `DEGRADED: <reason>`. Never block the build on network or API keys.
- Never silently drop a P0 requirement. If a P0 cannot be met, the build is FAILED and you say so.
- Finish with `git add -A && git commit -m "WhyGuard v2: real Hindsight integration, HTTP API, git hook, expanded tests"` and output the Section 15 block only.

## 1. Mission
WhyGuard is the memory that knows why critical code exists, and when that reason no longer holds. v2 must:
1. Store rationales in **real Hindsight** when available (retain / recall / reflect), and in a deterministic offline mock when not.
2. Let a developer ask, before editing a file, "why does this exist and does my change break the reason?" and get a verdict grounded in retrieved memories.
3. Detect when new facts make an old safeguard obsolete (the "reason no longer holds" moment).
4. Expose this through a CLI, an HTTP API, and a git pre-commit hook.
5. Prove it all with a 15+ assertion selftest and a repo a stranger can clone and run.

## 2. Truthfulness contract (hard failures — same as v1, plus additions)
1. No invented Hindsight APIs, ports, method names, or env vars. Verify from the installed package and record the source in `NOTES_hindsight_api.md`.
2. No fabricated incidents, tickets, benchmarks, timestamps, or "handles X" claims.
3. No fake output. Every command in README must be one you ran; paste real output.
4. No silent failure and no `except: pass`.
5. No hardcoded verdicts; SAFE/RISK/OBSOLETE must come from recall+reflect logic (mock rules are allowed only in MockBackend, documented).
6. No secrets, no `.env`, no absolute paths, no personal data in repo.
7. No `TODO`, `FIXME`, `pass # implement` in any code path the demo touches.
8. **NEW:** Every backend-dependent output must include `"backend": "hindsight" | "mock"` so the user never confuses the two.
9. **NEW:** Never describe the project as a demo, prototype, or hackathon project in README, code comments, commit messages, or output. Describe the future-complete product.
10. **NEW:** The word "hackathon" must not appear anywhere in the repo, including commit messages.
11. **NEW:** Do not copy code from external repositories. Prior art may be cited in README with a link and license note only.
12. **NEW:** Do not add a web framework if it fails to install in 60 seconds. Use the Python stdlib HTTP server instead. The HTTP API is P0; FastAPI is optional.

## 3. Scope tiers (stop at the tier boundary; do not exceed P1 unless P0+P1 are done and verified)
### P0 — must all work and be in DoD
1. `--backend auto|mock|hindsight` flag on every command and the env var `WHYGUARD_BACKEND` as default.
2. Real `HindsightBackend` implemented against verified signatures (see Section 6). If the package cannot be installed, the backend must raise a clear `RuntimeError("hindsight-client not installed: pip install hindsight-client")` rather than a placeholder, and `auto` must fall back to mock with a stderr note.
3. Extended rationale schema (Section 5) with `id`, `repo`, `file`, `function`, `line_range`, `reason`, `constraint`, `source`, `author`, `created_at`, `review_after`, `related`, `status`.
4. CLI commands: `ingest`, `check`, `reevaluate`, `why`, `selftest`, `install-hook`, `serve`. All support `--json` except `selftest` and `install-hook`.
5. HTTP API on stdlib `http.server` (default `127.0.0.1:8765`): `GET /health`, `POST /ingest`, `POST /check`, `POST /reevaluate`. JSON in, JSON out, proper status codes (200/400/404/409/503).
6. `check` reads either `--change` text or `--diff-file` (unified diff) and only evaluates hunks touching the given file. Unknown file → `NO_RATIONALE` exit 2.
7. Staleness: any evidence with `review_after` in the past sets `stale: true` in the response.
8. Dedup by content hash tag `hash:<sha256[:12]>`; same file+function+hash → `deduped`, different hash → `updated`.
9. `selftest` with at least 15 assertions, all passing offline with `--backend mock`, including an HTTP API round-trip.
10. README with all 12 sections (Section 12), real captured output, and a mock-vs-hindsight matrix.

### P1 — only if P0 is fully verified, in this order
1. `install-hook`: writes `.git/hooks/pre-commit` that runs `whyguard.py check-diff --diff-file <(git diff --cached --unified=0)` on staged changes and blocks the commit if any verdict is `RISK` or `RE_EVALUATE`. Idempotent; installs once and prints where it wrote.
2. Conflict detection: when two active rationales for the same `file`+`function` have constraints that contradict (mock rule: one contains "must not exceed" with a smaller number than the other's "must be at least"), `why` reports `CONFLICT`.
3. `why <file>` human-readable output: file, function, reason, constraint, source, status, stale flag, related rationales, last verdict if any.
4. `tests/` with a `unittest` suite that runs `selftest` via subprocess plus direct unit tests for normalization, dedup, verdict parsing, and the HTTP API (using `urllib.request`, no extra deps).
5. `PLAN.md` and `VERIFICATION.md` committed in the repo root.

### P2 — do not start unless P0 and P1 are verified and time remains
1. Call-graph awareness with Python's `ast`: for a target file, list functions that call the guarded function, and include them in `why` output.
2. Minimal HTML page at `GET /` listing all rationales (read-only). No JS framework.
3. GitHub Actions workflow `.github/workflows/ci.yml` running `python3 -m unittest discover -s tests -v`.

If you reach P2 with less than 10 minutes left, stop and verify what exists instead of adding features.

## 4. Architecture v2
```
whyguard.py                 CLI entry
wg/
  __init__.py
  schema.py                 normalize paths, validate, build tags, content, hash
  store.py                  NEW: JSON store (.whyguard/store.json), atomic writes, index by file+function
  adapter.py                MemoryBackend Protocol; HindsightBackend (real); MockBackend (deterministic)
  core.py                   ingest/check/reevaluate/why orchestration; verdict parsing; staleness
  server.py                 NEW: stdlib http.server JSON API
  hooks.py                  NEW: pre-commit hook installer
tests/
  test_unit.py              NEW: normalization, dedup, verdict parsing
  test_api.py               NEW: HTTP API via urllib
  test_smoke.py             keep; may delegate to selftest
PLAN.md                     written FIRST, committed
VERIFICATION.md             written LAST, committed
```
Rules:
- `core.py` and `server.py` must never import `hindsight_client`. Only `adapter.py` does, lazily inside `HindsightBackend.__init__`.
- `MockBackend` is deterministic: same inputs → same outputs. It uses `.whyguard/store.json` and the keyword rules in Section 7. It never opens a socket.
- `auto` selection: try `HindsightBackend` health check with a 2-second timeout; on any failure use `MockBackend` and print `backend=mock (hindsight unavailable: <reason>)` to stderr. `hindsight` selection must NOT fall back — it exits 3 with the reason.
- Exit codes unchanged: `0` ok, `2` no rationale, `3` backend unavailable, `4` invalid input, `5` conflict (hook uses this).

## 5. Rationale schema v2
```json
{
  "id": "payments-retry-calculate_backoff-a1b2c3d4",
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
  "related": ["auth-token_cache-cache_ttl-9f8e7d6c"],
  "status": "active"
}
```
- `id` = `slug(repo)-slug(function)-sha256(canonical_json)[:8]`; stable across re-ingests of identical content.
- Paths normalized to repo-relative POSIX, lowercase, forward slashes, no leading `./`, reject `..` escapes.
- Tags: `repo:<repo>`, `file:<file>`, `fn:<function>`, `type:rationale`, `hash:<sha256[:12]>`, `status:<status>`.
- `related` may be empty; if present, both ids must exist after ingest or the ingest fails with exit 4 and a clear message.

## 6. Hindsight verification protocol (timebox 15 minutes, then record and move on)
Run in this exact order, capture real output into `NOTES_hindsight_api.md` with the source of each fact:
1. `python3 -m pip install --quiet hindsight-client` (record exit code).
2. `python3 -c "import hindsight_client as h; print(getattr(h,'__version__','?')); print([n for n in dir(h) if not n.startswith('_')])"`.
3. `python3 -c "import inspect, hindsight_client as h; print(inspect.signature(h.Hindsight))"` — adjust class name to what step 2 revealed.
4. `python3 -c "import inspect, hindsight_client as h; print(inspect.signature(h.Hindsight.retain)); print(inspect.signature(h.Hindsight.recall)); print(inspect.signature(h.Hindsight.reflect))"`.
5. `which hindsight-api && hindsight-api --help` (record the actual command name and default port if printed).
6. Search the installed package for env vars: `python3 -c "import hindsight_client, pathlib; p=pathlib.Path(hindsight_client.__file__).parent; print(list(p.rglob('*.py'))[:20])"` then `grep -rE "BASE_URL|API_KEY|os.environ" <package_dir>`.
7. Write `NOTES_hindsight_api.md` with a table: Fact | Value | Source. Every row must have a source (installed package, `--help`, or an official docs URL). If a fact is unknown, write `UNVERIFIED: <what>`.
8. Implement `HindsightBackend` against ONLY verified signatures. For any method whose signature is unknown, raise `RuntimeError("UNVERIFIED: <method> — see NOTES_hindsight_api.md")` at call time, and `auto` will fall back to mock.
9. Official links for README (exact, do not substitute): `https://github.com/vectorize-io/hindsight`, `https://hindsight.vectorize.io/`, `https://vectorize.io/what-is-agent-memory`.

If `pip install` fails (no network, Python version mismatch, package name differs), do not invent anything: add `hindsight-client` to `requirements.txt` under `# optional real backend`, leave `HindsightBackend` raising the clear RuntimeError above, record `DEGRADED: hindsight-client not installable — <exact error>` in `VERIFICATION.md`, and keep going with P0 mock path. A readable adapter with an honest runtime error scores better than a fabricated API.

## 7. MockBackend rules (deterministic, documented in code)
- Store: `.whyguard/store.json` (gitignored), atomic write via temp file + `os.replace`.
- Recall: filter by tag overlap on `file:`/`fn:` first; score by keyword overlap between query and `reason`+`constraint`; return top 5 with `{id,text,tags,metadata}`.
- Reflect for `check`: lowercase change text; if it contains any of `remove|delete|disable|drop|reduce|lower|shorten|bypass|skip|raise|increase` AND evidence has a non-empty `constraint` → `RISK`; if it contains any of `rename|comment|typo|format|log|docstring` and none of the risky verbs → `SAFE`; else `RE_EVALUATE`.
- Reflect for `reevaluate`: fact contains any of `deprecated|removed|migrated|replaced|no longer|shut down|decommission|timeout is now|increased to|limit removed` → `OBSOLETE`; `still|unchanged|remains` → `STILL_VALID`; else `UNCERTAIN`.
- Verdict parser (both backends): case-insensitive word-boundary search for the enum tokens; strip markdown; cap `reason`/`explanation` at 400 chars; if no token found → `RE_EVALUATE` (check) / `UNCERTAIN` (reevaluate), and print the raw answer to stderr.

## 8. Edge cases (each must have a branch or a test; new ones marked)
| # | Case | Required behavior |
|---|---|---|
| 1 | `--file` empty | exit 4 `file is required` |
| 2 | Path with `..`, absolute, backslashes, `./` | normalize; reject escapes with exit 4 |
| 3 | Invalid JSON | exit 4 with line/field error |
| 4 | Missing `file` or `reason` | exit 4 listing missing fields |
| 5 | Duplicate ingest | same hash → `deduped`; different → `updated`; id stable for same content |
| 6 | Empty recall | `NO_RATIONALE`, exit 2 |
| 7 | Backend down | auto → mock + stderr note; explicit hindsight → exit 3 |
| 8 | Reflect prose without token | fallback enum + raw on stderr |
| 9 | Change text > 8000 chars | truncate + `[truncated]` |
| 10 | Non-ASCII/emoji | UTF-8 preserved, `ensure_ascii=False` |
| 11 | `review_after` past | `stale: true`, verdict still computed |
| 12 | Tag case/whitespace | normalized lowercase, trimmed |
| 13 | Missing env var for real backend | error names the exact var; no traceback |
| 14 | **NEW** `related` id not found after ingest | exit 4, message names the missing id |
| 15 | **NEW** concurrent `ingest` from two processes | atomic write prevents corruption; second sees first's entries |
| 16 | **NEW** HTTP body not JSON or missing fields | 400 with JSON error object |
| 17 | **NEW** HTTP unknown route | 404 JSON |
| 18 | **NEW** `check-diff` with a diff touching multiple files | only evaluate the requested file; ignore others |
| 19 | **NEW** pre-commit hook blocks a RISK commit | commit exits 5, hook prints verdict + file, message says how to bypass with `WHYGUARD_SKIP=1` |
| 20 | **NEW** `install-hook` run twice | second run is a no-op, exits 0 |
| 21 | **NEW** store file corrupt | back up to `.whyguard/store.corrupt-<ts>.json`, start empty, warn on stderr |
| 22 | **NEW** symlink or binary file passed to `check` | binary → exit 4 `binary file not supported`; symlink resolved then normalized |
| 23 | **NEW** `--backend hindsight` with package missing | exit 3, message `pip install hindsight-client` |
| 24 | **NEW** `review_after` malformed date | treat as no expiry, warn on stderr |

## 9. Sample data v2 (extend, keep v1 entries)
`sample_input/rationales.json` must contain at least 4 rationales:
1. v1 `payments/retry.py` / `calculate_backoff` (review_after in the past → tests staleness).
2. v1 `auth/token_cache.py` / `cache_ttl` (review_after in the future).
3. NEW `orders/idempotency.py` / `dedupe_window` with a constraint "dedupe window must be at least 10 minutes", `related` linking to #1.
4. NEW `orders/idempotency.py` / `dedupe_window` second entry with a contradicting constraint "dedupe window must not exceed 5 minutes" → triggers P1 conflict detection.
`sample_input/proposed_change.txt` stays as v1. Add `sample_input/benign_change.txt` with `Rename jitter to spread for clarity.` Add `sample_input/diff.patch` — a real unified diff touching `payments/retry.py` for `check-diff` and hook tests. `sample_output/*.json` regenerated from real runs (one new file: `why_conflict.json`).

## 10. Tests (≥ 20 assertions total)
`python3 -m unittest discover -s tests -v` must pass with `--backend mock` and no network:
- `test_unit.py`: path normalization (5 cases), dedup, id stability, verdict parser (6 cases), staleness date parse (3 cases).
- `test_api.py`: start `server.py` in a subprocess on an ephemeral port, round-trip `/health`, `/ingest`, `/check`, `/reevaluate`, plus 400 and 404 cases; tear down cleanly.
- `test_smoke.py`: runs `python3 whyguard.py selftest` and asserts `SELFTEST:` line contains `PASS`.
- `selftest` in `whyguard.py` must have ≥ 15 assertions and print `SELFTEST: N/N PASS` or list failures and exit 1. It must include the HTTP API round-trip and one mock-vs-auto backend selection check.

## 11. Build order (timeboxes are hard)
1. **0:00–0:10 Phase 0 — Plan.** Inspect repo, run `python3 whyguard.py selftest` to confirm baseline, then write `PLAN.md`: current state, file-by-file change list, assumption list, risk register, P0/P1/P2 cut line. Commit `PLAN.md`.
2. **0:10–0:25 Hindsight verification.** Section 6. Write `NOTES_hindsight_api.md`. If install fails in 3 min, record DEGRADED and stop this phase.
3. **0:25–0:40 Schema + store + adapter.** `schema.py`, `store.py`, `adapter.py` (real HindsightBackend against verified signatures, MockBackend per Section 7, `--backend` selection).
4. **0:40–0:55 Core + CLI.** `core.py` (ingest/check/reevaluate/why, verdict parsing, staleness, conflict), `whyguard.py` commands, exit codes, `--json`.
5. **0:55–1:05 Server + hook (P1 items 1–3).** `server.py`, `hooks.py`, `check-diff`, conflict detection.
6. **1:05–1:15 Data + tests.** Sample data v2, regenerate `sample_output/`, `selftest` ≥ 15, `tests/` ≥ 20 assertions. Fix until green.
7. **1:15–1:25 Phase 6 — Verification.** Run every command in README and demo script, capture real output into `VERIFICATION.md` (command → exit code → first line of output). Write DoD PASS/FAIL. Fix only regressions, no new features.
8. **1:25–1:30 README + commit.** Section 12. `.gitignore` must include `.env`, `.whyguard/`, `__pycache__/`, `*.pyc`, `.venv/`, `store.corrupt-*.json`. Commit. Output Section 15.

If you fall behind: cut P1 items 4–5 and P2 entirely; never cut P0 items 1, 3, 4, 6, 7, 9, 10.

## 12. README v2 sections (exact)
1. Title + one-line pitch
2. Problem (3–4 lines, no hype)
3. How it works (ASCII architecture diagram showing CLI → core → adapter → Hindsight)
4. Hindsight integration (what is stored, what is queried, the retain/recall/reflect flow, one real code snippet from `wg/adapter.py`)
5. Setup (`python3 -m venv .venv`, activate, `pip install -r requirements.txt`)
6. Run commands — all seven CLI commands with real captured output
7. Sample input / output paths
8. Mock vs Hindsight matrix (row per capability, two columns, what works offline vs with the backend)
9. Demo video link placeholder: `[Demo video](YOUR_VIDEO_URL)`
10. Limitations (honest, 3–4 bullets: e.g., line_range is advisory, conflict detection is heuristic, no auth on the HTTP API, in-process mock store is single-machine)
11. Roadmap (3 bullets max)
12. Links: Hindsight GitHub, Hindsight docs, Vectorize agent memory page
13. License: MIT
No "hackathon" anywhere. No "demo-quality" self-description.

## 13. requirements.txt
- Core: stdlib only. Do not list `json`, `os`, `re`, `pathlib`, `hashlib`, `argparse`, `datetime`, `http`, `urllib`, `unittest`, `subprocess`, `tempfile`, `sys`.
- Optional: `hindsight-client  # optional real backend, see NOTES_hindsight_api.md`.
- Only add a package if you imported it and verified installation. No FastAPI unless installed and tested within 60 seconds; the stdlib server is the default.

## 14. Definition of Done (verify each; report PASS/FAIL in VERIFICATION.md)
- [ ] `PLAN.md`, `NOTES_hindsight_api.md`, `VERIFICATION.md` exist and are committed
- [ ] Baseline v1 `selftest` still passes (no regression)
- [ ] `python3 whyguard.py selftest` prints `SELFTEST: N/N PASS` with N ≥ 15
- [ ] `python3 -m unittest discover -s tests -v` passes offline, ≥ 20 assertions total
- [ ] `ingest`, `check` (safe + risk + no-rationale), `reevaluate` (obsolete + still-valid), `why`, `serve` all run with `--json` where applicable
- [ ] `--backend mock`, `--backend auto`, `--backend hindsight` each behave per Section 4 (auto fallback noted on stderr; hindsight exits 3 with clear message when package/server missing)
- [ ] HTTP API: `/health` 200, `/ingest` 200, `/check` 200, malformed body 400, unknown route 404
- [ ] `check-diff` on `sample_input/diff.patch` evaluates only the target file
- [ ] `install-hook` is idempotent; a RISK commit is blocked with exit 5; `WHYGUARD_SKIP=1` bypasses
- [ ] Conflict pair in sample data produces `CONFLICT` in `why`
- [ ] Stale rationale produces `stale: true`; malformed date warns and does not crash
- [ ] Corrupt store is backed up and rebuilt, warning on stderr
- [ ] `sample_output/*.json` are real captured outputs from the final code
- [ ] No secrets, no `.env`, no absolute paths, no TODO in shipped paths, no "hackathon" anywhere
- [ ] README has all 13 sections with real output and the mock-vs-Hindsight matrix
- [ ] `git status` clean after commit; `.whyguard/` and `.env` ignored
- [ ] Final report matches Section 15

## 15. Final output format (your last message; nothing else)
```
FILES_ADDED: <list>
FILES_CHANGED: <list>
COMMANDS_RUN: <command (exit) — one line each>
SELFTEST: <exact line>
UNITTESTS: <passed/total>
HINDSIGHT_STATUS: verified | degraded | unavailable — <one-line reason>
BACKEND_MATRIX: mock=PASS auto=PASS hindsight=<PASS|exit3 expected>
P0: <n/n PASS>
P1: <n/n PASS|SKIPPED>
P2: <n/n PASS|SKIPPED>
DOD: <16 lines PASS/FAIL>
UNVERIFIED: <list or none>
NEXT: git push -u origin ujjwal
```
No prose beyond this block.

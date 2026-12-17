# WhyGuard v2 Build Plan

## 1. Current Baseline State
- Branch: `ujjwal` (HEAD `e939609`, clean working tree).
- Existing modules: `whyguard.py`, `wg/__init__.py`, `wg/schema.py`, `wg/adapter.py`, `wg/core.py`.
- Existing baseline verification: `python3 whyguard.py selftest` passes (`SELFTEST: 10/10 PASS`); `tests/test_smoke.py` passes (4 tests).
- Existing v1 Hindsight status: `hindsight-client` not yet installed in Python 3.14.7; will execute Phase 1 (`pip install hindsight-client` + `inspect.signature` verification) before adapting `wg/adapter.py`.

## 2. File-by-File Change List
- **Add `wg/store.py`**: Persistent JSON store (`.whyguard/store.json`) with atomic write via temp file + `os.replace`, file locking (`fcntl.flock`) for concurrent `ingest`, file+function index, and corrupt store backup (`.whyguard/store.corrupt-<ts>.json`).
- **Update `wg/schema.py`**: Extend rationale schema to v2 (`id`, `repo`, `file`, `function`, `line_range`, `reason`, `constraint`, `source`, `author`, `created_at`, `review_after`, `related`, `status`), stable deterministic ID generation, symlink resolution + binary rejection, tag normalization (`status:<status>` included).
- **Update `wg/adapter.py`**: Lazily import `hindsight_client` inside `HindsightBackend.__init__`, implement verified signatures (or clear `RuntimeError("hindsight-client not installed: pip install hindsight-client")` / `UNVERIFIED` notice), support `--backend auto|mock|hindsight` with `WHYGUARD_BACKEND` default (and `WHYGUARD_MODE` backwards compatibility), and use `JsonStore` in `MockBackend`.
- **Update `wg/core.py`**: Add `related` ID existence validation on ingest, unified diff parsing for `check --diff-file` and `check-diff`, malformed `review_after` warning without crash, `why` command orchestration with heuristic `CONFLICT` detection (`must be at least` vs `must not exceed`), and `EXIT_CONFLICT = 5`.
- **Add `wg/server.py`**: Stdlib `ThreadingHTTPServer` HTTP API (`127.0.0.1:8765` default) exposing `GET /health`, `POST /ingest`, `POST /check`, `POST /reevaluate`, `GET /why`, and proper 200/400/404/409/503 JSON responses.
- **Add `wg/hooks.py`**: Idempotent `.git/hooks/pre-commit` installer running `whyguard.py check-diff`, blocking `RISK` / `RE_EVALUATE` commits with exit 5 and `WHYGUARD_SKIP=1` bypass instructions.
- **Update `whyguard.py`**: Add `--backend auto|mock|hindsight` across commands, add `why`, `check-diff`, `install-hook`, `serve` commands, expand `selftest` to >= 15 assertions (including HTTP API round-trip and backend selection check).
- **Update `sample_input/` and `sample_output/`**: Extend `sample_input/rationales.json` to 4 rationales (including `related` link and conflict pair), add `sample_input/benign_change.txt` and `sample_input/diff.patch`, regenerate `sample_output/check_safe.json`, `check_risk.json`, `reevaluate_obsolete.json`, and add `why_conflict.json`.
- **Add `tests/test_unit.py`, `tests/test_api.py`, update `tests/test_smoke.py`**: Cover >= 20 assertions offline (`--backend mock`).
- **Update `.gitignore`, `requirements.txt`, `NOTES_hindsight_api.md`, `README.md`, add `VERIFICATION.md`**: Ignore `store.corrupt-*.json`, document real Hindsight verification and all 13 README sections with real output.

## 3. Assumptions
1. Core CLI and HTTP server remain stdlib-only so offline `--backend mock` execution requires zero external packages.
2. When `id` is omitted in input rationale JSON, `id` is generated deterministically as `<slug(repo)>-<slug(function or file)>-<sha256[:8]>` from canonical fields; when an explicit `id` is provided, it is validated and preserved so cross-references via `related` remain stable.
3. For `MockBackend` compatibility with v1, `.whyguard/store.json` is the primary store path (with `MockBackend(store_path=...)` continuing to support isolated test paths).
4. In `why` conflict detection, numeric thresholds with matching time units or unitless numbers are compared (`must not exceed <N>` < `must be at least <M>` -> `CONFLICT`, exit 5).
5. Unknown route or `NO_RATIONALE` on HTTP `POST /check` / `POST /reevaluate` / `GET /why` uses 404 JSON; `CONFLICT` on `GET /why` uses 409 JSON; invalid JSON or missing fields uses 400 JSON; unavailable Hindsight backend in explicit `hindsight` mode uses 503 JSON.

## 4. Risk Register
- **Risk**: `hindsight-client` fails to install on Python 3.14.7 or network environment.
  - **Mitigation**: Execute Section 6 in Phase 1 with a tight timeout; if install fails, record exact error in `NOTES_hindsight_api.md` and `VERIFICATION.md` (`DEGRADED`) and raise clear `RuntimeError("hindsight-client not installed: pip install hindsight-client")` in `HindsightBackend`, keeping `auto` -> `MockBackend` green.
- **Risk**: Concurrent `ingest` processes corrupt `.whyguard/store.json`.
  - **Mitigation**: Serialize read-modify-write via `fcntl.flock` on `.whyguard/store.lock` and write atomically via temp file + `os.replace`.
- **Risk**: Pre-commit hook breaks in git worktrees or subdirectories.
  - **Mitigation**: Resolve git directory via `git rev-parse --git-dir` and keep hook marker idempotent.

## 5. P0 / P1 / P2 Scope Cut Line
- **P0 (Mandatory)**: `--backend auto|mock|hindsight` + `WHYGUARD_BACKEND`, verified or cleanly guarded `HindsightBackend`, v2 rationale schema, 7 CLI commands (`ingest`, `check`, `reevaluate`, `why`, `selftest`, `install-hook`, `serve`), stdlib HTTP API, `check --diff-file`, staleness, dedup, `selftest >= 15`, 13-section README.
- **P1 (In Scope)**: `install-hook` + `check-diff`, `CONFLICT` detection, rich human-readable `why <file>` output, `tests/test_unit.py` + `tests/test_api.py` + `tests/test_smoke.py`, `PLAN.md` + `VERIFICATION.md`.
- **P2 (Deferred unless time permits after P0+P1 verification)**: AST call-graph awareness in `why`, read-only HTML at `GET /`, `.github/workflows/ci.yml`.

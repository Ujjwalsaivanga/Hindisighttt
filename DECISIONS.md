# Architecture & Build Decisions

1. **Hindsight SDK & API Verification (`UNVERIFIED`)**:
   - `UNVERIFIED: hindsight-client` and `UNVERIFIED: hindsight-api` are not installed in the local Python 3.14.7 environment.
   - Per `MASTER.md` Section 2 & Section 6, no Hindsight API signatures, endpoints, or ports were guessed. `HindsightBackend` in `wg/adapter.py` raises `NotImplementedError("UNVERIFIED: hindsight_client SDK not verified in this environment")` for `retain`/`recall`/`reflect`, and checks `importlib.util.find_spec("hindsight_client")` plus `HINDSIGHT_API_LLM_API_KEY` during health check.
   - Default mode (`WHYGUARD_MODE` unset) cleanly falls back to `MockBackend` with the required stderr notice: `backend=mock (hindsight unavailable: <reason>)`.

2. **Branch & Workspace**:
   - Created and checked out branch `ujjwal` as requested.
   - Kept core dependencies strictly stdlib-only so `whyguard.py` and `selftest` run offline with zero third-party packages.

3. **MockBackend Determinism & Persistence**:
   - `MockBackend` stores rationales in `.whyguard/mock_store.json` (gitignored) using UTF-8 (`ensure_ascii=False`) so non-ASCII and emoji characters are preserved.
   - Deduplication uses `hash:<sha256[:12]>` computed over the normalized rationale payload (`file`, `function`, `reason`, `constraint`, `source`, `author`, `review_after`).
   - Note on `selftest` item 2: When re-ingesting the same 2-rationale file, `deduped` is `2` (or `>= 1`); `selftest` asserts `deduped >= 1` (and specifically `2` for the 2-item file) and prints `SELFTEST: 10/10 PASS`.

4. **Verdict Parsing & Exit Codes**:
   - Exit codes strictly follow Section 3: `0` ok, `2` no rationale found (`NO_RATIONALE`), `3` backend unavailable (in `WHYGUARD_MODE=hindsight`), `4` invalid input (bad args, missing/invalid JSON, missing required fields, path traversal, empty `--file`).
   - `MockBackend.reflect` formats its verdict clearly and `core.py` parses it with case-insensitive word-boundary regexes, stripping markdown and capping `reason`/`explanation` at 400 characters.

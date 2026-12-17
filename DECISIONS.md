# Architecture & Build Decisions

1. **Hindsight SDK Verification (`hindsight-client==1.3.2`)**:
   - `hindsight-client==1.3.2` was installed and inspected directly via Python `inspect.signature` (`NOTES_hindsight_api.md`).
   - `HindsightBackend` in `wg/adapter.py` lazily imports `Hindsight` inside `__init__` and implements `retain`, `recall`, `reflect`, and `get_version` health checks against verified SDK signatures.
   - `hindsight-api` server CLI is not installed in the local environment (`UNVERIFIED`), so `--backend auto` falls back cleanly to `MockBackend` with stderr diagnostics, while `--backend hindsight` exits `3` when credentials or a running server are missing.

2. **Storage & Concurrency (`wg/store.py`)**:
   - `MockBackend` persists memories in `.whyguard/store.json` (gitignored) using `fcntl.flock` exclusive locking and atomic `tempfile` + `os.replace` writes.
   - Corrupt store files are automatically backed up to `.whyguard/store.corrupt-<timestamp>.json` with a stderr warning before starting fresh.

3. **Schema v2 & Conflict Detection**:
   - Extended schema supports `id`, `repo`, `file`, `function`, `line_range`, `reason`, `constraint`, `source`, `author`, `created_at`, `review_after`, `related`, and `status`.
   - `related` IDs are verified during `ingest_rationales` against existing memories and the incoming batch; missing references exit `4`.
   - `why` detects heuristic numeric contradictions (`must be at least` vs `must not exceed`) among active rationales sharing `file` + `function` and reports `CONFLICT` with exit `5`.

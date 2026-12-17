# MASTER.md — WhyGuard: 10-Minute Build Contract

## 0. Operating mode (read first)
You are an autonomous coding agent. Execute this file end to end in ONE pass.
- Do NOT ask clarifying questions. Make a reasonable decision, record it in `DECISIONS.md`.
- Timebox: 10 minutes. Prefer a working, tested mock-backed prototype over an unverified integration.
- Never block the build waiting for network, API keys, or a running server.
- At the end, output only: files created, commands run, verified output, and the DoD checklist result.
- Commit everything at the end. Do not push (user pushes manually).

## 1. Mission
Build **WhyGuard**: a CLI tool that stores the *reason* critical code exists in Hindsight agent memory, recalls that reason before code is changed, warns when a change would break the reason, and re-evaluates whether the reason still holds when new facts arrive.

One-sentence pitch: *"The memory that knows why your code exists, and when that reason no longer holds."*

## 2. Truthfulness contract (non-negotiable)
These are hard failures. If any is true, the build is rejected:
1. **No invented APIs.** Never guess Hindsight method names, parameter names, endpoints, ports, or package names. Verify first (Section 6). If unverified, use the mock backend.
2. **No fabricated evidence.** Do not invent incident IDs, ticket numbers, timestamps, benchmark numbers, user counts, latency figures, or "handles X" claims.
3. **No fake output.** Every command shown in README must be one you actually ran, with real captured output.
4. **No silent failure.** Never `except: pass`. Never return a success verdict when the backend failed.
5. **No hardcoded verdicts.** `SAFE` / `RISK` / `RE_EVALUATE` must come from recall+reflect logic (or documented mock rules), not a constant.
6. **No secrets in repo.** No API keys, tokens, `.env`, cookies, or personal paths. Add `.env.example` only.
7. **No placeholder shipped paths.** No `TODO`, `FIXME`, `pass  # implement` in code paths the demo touches.
8. **No scope creep.** CLI only. No web UI, no database, no auth, no Docker, no Kubernetes.
9. **No vendoring.** Do not copy code from random high-star repos. Prior art may be referenced in README with a link and license note only.
10. **No renamed files.** The file tree in Section 5 is fixed. Add files only if strictly required, and update `requirements.txt` + README.

If you cannot verify something, write `UNVERIFIED:` in `DECISIONS.md`, keep the mock path green, and move on.

## 3. Domain model
A **Rationale** is a memory about why code exists:
```json
{
  "file": "payments/retry.py",
  "function": "calculate_backoff",
  "reason": "Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.",
  "constraint": "Total wait must stay under 30s to avoid checkout timeout.",
  "source": "INC-4421 postmortem",
  "author": "jane.doe@example.com",
  "review_after": "2025-06-01"
}
```
`file` is normalized to repo-relative POSIX path (lowercase, forward slashes, no leading `./`, no `..`).
Tags for every memory: `repo:whyguard`, `file:<normalized_file>`, `fn:<function>`, `type:rationale`.

### Verdict enums (exact strings)
- Check: `SAFE`, `RISK`, `RE_EVALUATE`, `NO_RATIONALE`
- Re-evaluate: `STILL_VALID`, `OBSOLETE`, `UNCERTAIN`, `NO_RATIONALE`

### Exit codes
`0` ok · `2` no rationale found · `3` backend unavailable · `4` invalid input

## 4. Architecture
```
CLI (whyguard.py)
  └─ wg/core.py        ingest / check / reevaluate orchestration
       └─ wg/adapter.py   MemoryBackend interface
            ├─ HindsightBackend  (real, used only if verified)
            └─ MockBackend       (deterministic, offline, default)
  └─ wg/schema.py      validation + normalization
```
`get_backend()` selection order:
1. `WHYGUARD_MODE=mock` → MockBackend
2. `WHYGUARD_MODE=hindsight` → HindsightBackend; if import/config/server check fails → exit 3 with clear message (do NOT silently fall back unless `WHYGUARD_ALLOW_FALLBACK=1`)
3. Default (unset) → try HindsightBackend health check with 2s timeout; if fail → MockBackend, and print `backend=mock (hindsight unavailable: <reason>)` to stderr.

`MemoryBackend` protocol (fixed):
```python
class MemoryBackend(Protocol):
    name: str
    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str: ...
    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]: ...
    def reflect(self, query: str, budget: str = "mid") -> str: ...
```
`recall` returns `[{"id": str, "text": str, "tags": [str], "metadata": dict}]`.
All Hindsight-specific code lives ONLY in `wg/adapter.py`. Core never imports `hindsight_client`.

## 5. Exact file tree
```
whyguard/
├── MASTER.md
├── README.md
├── DECISIONS.md
├── NOTES_hindsight_api.md
├── requirements.txt
├── .env.example
├── .gitignore
├── whyguard.py
├── wg/
│   ├── __init__.py
│   ├── schema.py
│   ├── adapter.py
│   └── core.py
├── sample_input/
│   ├── rationales.json
│   └── proposed_change.txt
├── sample_output/
│   ├── check_safe.json
│   ├── check_risk.json
│   └── reevaluate_obsolete.json
├── tests/
│   └── test_smoke.py
└── demo/
    └── demo_script.sh
```

## 6. Hindsight verification protocol (max 2 minutes, then move on)
Run these in order, capture real output into `NOTES_hindsight_api.md`:
1. `python -c "import hindsight_client as h; print(getattr(h,'__version__','?')); print([n for n in dir(h) if not n.startswith('_')])"`
2. `python -c "import inspect, hindsight_client as h; print(inspect.signature(h.Hindsight))"` (adjust class name to what step 1 revealed)
3. `pip show hindsight-client hindsight-api` and `hindsight-api --help` (record actual command name and default port)
4. Check env vars required: `HINDSIGHT_API_LLM_API_KEY`, base URL (record what docs/package say; do not guess)
5. Write into `NOTES_hindsight_api.md`: package name, class name, constructor args, method names, signatures, default port, required env vars, and the source of each fact (`installed package` / `--help` / `docs URL`).
6. Implement `HindsightBackend` against the VERIFIED surface only. If any signature is unknown, leave that method raising `NotImplementedError("UNVERIFIED: <what>")` and keep default mode = mock.
7. Official links to use in README/docs (do not substitute): `https://github.com/vectorize-io/hindsight`, `https://hindsight.vectorize.io/`, `https://vectorize.io/what-is-agent-memory`.

## 7. CLI contract
```
python whyguard.py ingest --input sample_input/rationales.json [--json]
python whyguard.py check --file payments/retry.py --change-file sample_input/proposed_change.txt [--json]
python whyguard.py reevaluate --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout." [--json]
python whyguard.py selftest
```
Rules:
- `--json` prints a single JSON object to stdout and nothing else; diagnostics go to stderr.
- No `--json` prints a short human summary.
- `ingest` accepts `{ "rationales": [ ... ] }` or a bare list.
- `check` reads change text from `--change-file` or `--change`.
- `reevaluate` requires `--file` and `--fact`.
- Unknown args → exit 4 with usage.

### Output shapes (exact)
`check --json`:
```json
{
  "file": "payments/retry.py",
  "function": "calculate_backoff",
  "verdict": "RISK",
  "reason": "Proposed change reduces total backoff below the 30s constraint.",
  "evidence": [{"id": "...", "text": "...", "tags": ["..."], "metadata": {}}],
  "stale": false,
  "backend": "mock"
}
```
`reevaluate --json`:
```json
{
  "file": "payments/retry.py",
  "fact": "Payment gateway migrated to provider with 60s timeout.",
  "still_valid": false,
  "verdict": "OBSOLETE",
  "explanation": "The 30s constraint was tied to the old gateway timeout.",
  "evidence": [],
  "backend": "mock"
}
```

### Verdict parsing
The reflect answer must be parsed, never trusted blindly:
- Search for `SAFE`, `RISK`, `RE_EVALUATE` (check) or `STILL_VALID`, `OBSOLETE`, `UNCERTAIN` (reevaluate) case-insensitively, with word boundaries.
- Map `SAFE TO CHANGE`/`SAFE` → `SAFE`; `RISK`/`RISK:` → `RISK`; `RE-EVALUATE`/`REEVALUATE`/`RE-EVALUATE:` → `RE_EVALUATE`.
- If no token found → `RE_EVALUATE` (check) / `UNCERTAIN` (reevaluate), and include `raw_answer` in stderr diagnostics.
- Strip markdown, limit `reason`/`explanation` to 400 chars.
- Staleness: if any evidence has `review_after` earlier than today (UTC), set `stale: true` (still return verdict).
- Empty recall → `NO_RATIONALE`, `reason: "No stored rationale for <file>."`, exit code 2.

### MockBackend rules (deterministic, documented in code comments and README)
Store: `.whyguard/mock_store.json` (gitignored). Recall: score by tag match on `file:`/`fn:` first, then keyword overlap between query and `reason`/`constraint`; return top 5. Reflect: build prompt string, then apply keyword rules:
- check: change text (lowercased) contains any of `remove`, `delete`, `disable`, `drop`, `reduce`, `lower`, `shorten`, `bypass`, `skip`, `raise`, `increase` AND evidence contains a constraint → `RISK`; benign words (`rename`, `comment`, `typo`, `format`, `log`, `docstring`) with no constraint-related change → `SAFE`; otherwise `RE_EVALUATE`.
- reevaluate: fact contains any of `deprecated`, `removed`, `migrated`, `replaced`, `no longer`, `shut down`, `decommission`, `timeout is now`, `increased to`, `limit removed` → `OBSOLETE`; contradictory-sounding (`still`, `unchanged`, `remains`) → `STILL_VALID`; else `UNCERTAIN`.
- The mock MUST NOT read any network. The mock MUST be what `selftest` uses.

## 8. Edge cases (must be handled; add a test or explicit branch each)
| # | Case | Required behavior |
|---|---|---|
| 1 | `--file` empty/whitespace | exit 4, message `file is required` |
| 2 | Path with `..`, absolute path, backslashes, `./` | normalize to repo-relative POSIX; reject if still escapes repo root |
| 3 | Invalid JSON input | exit 4 with line/field error |
| 4 | Rationale missing `file`, `reason` | exit 4 listing missing fields |
| 5 | Duplicate ingest (same file+function) | content hash tag `hash:<sha256[:12]>`; if same hash exists → skip and report `deduped`; if different → retain new + report `updated` |
| 6 | Empty recall | `NO_RATIONALE`, exit 2 |
| 7 | Backend down / timeout (2s) | default mode → mock + stderr note; explicit hindsight mode → exit 3 |
| 8 | Reflect returns prose without verdict token | fallback enum + `raw_answer` on stderr |
| 9 | Very long change text (>8000 chars) | truncate to 8000 + append `[truncated]` |
| 10 | Non-ASCII / emoji in reason or fact | preserve UTF-8; write JSON with `ensure_ascii=False` |
| 11 | `review_after` in the past | `stale: true`, verdict still computed |
| 12 | Tag case / whitespace differences | tags normalized lowercase, trimmed |
| 13 | Missing env var for real backend | clear error naming the exact missing var; no traceback dump |
| 14 | `sample_input` file missing | exit 4 with path in message |
| 15 | Output directory missing | create `sample_output/` if needed |

## 9. Sample data (create exactly this)
`sample_input/rationales.json`:
```json
{
  "rationales": [
    {
      "file": "payments/retry.py",
      "function": "calculate_backoff",
      "reason": "Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.",
      "constraint": "Total wait must stay under 30s to avoid checkout timeout.",
      "source": "INC-4421 postmortem",
      "author": "jane.doe@example.com",
      "review_after": "2025-06-01"
    },
    {
      "file": "auth/token_cache.py",
      "function": "cache_ttl",
      "reason": "TTL capped at 5 minutes because stale tokens caused 401 storms during the 2024 login outage.",
      "constraint": "TTL must not exceed 300 seconds.",
      "source": "auth outage review",
      "author": "sam.lee@example.com",
      "review_after": "2026-12-01"
    }
  ]
}
```
`sample_input/proposed_change.txt`:
```
Reduce calculate_backoff max sleep from 30s to 5s and remove the jitter term to simplify the function.
```
`sample_output/check_safe.json`, `check_risk.json`, `reevaluate_obsolete.json`: generate by actually running the CLI with `--json` and saving stdout. Do not hand-write them.

## 10. Selftest (must pass offline, no network, no API key)
`python whyguard.py selftest` runs, in a temp dir, and asserts:
1. ingest 2 rationales → `ingested: 2`
2. re-ingest same file → `deduped: 1`
3. check benign change (`rename variable`) on `payments/retry.py` → `SAFE`, exit 0
4. check risky change (sample file) → `RISK`, exit 0
5. check unknown file → `NO_RATIONALE`, exit 2
6. reevaluate with "Payment gateway migrated to provider with 60s timeout." → `OBSOLETE`
7. reevaluate with "The 30s constraint remains unchanged." → `STILL_VALID`
8. invalid JSON → exit 4
9. path traversal `../../etc/passwd` → exit 4
10. `review_after` in past on first rationale → `stale: true`
Print `SELFTEST: 10/10 PASS` or list failures and exit 1. `tests/test_smoke.py` may simply invoke `selftest` via subprocess, or mirror these assertions.

## 11. Build order (follow strictly)
1. **0:00–0:02** — Write `NOTES_hindsight_api.md` using Section 6 protocol. Do not exceed 2 min.
2. **0:02–0:05** — Create tree. Write `schema.py` (normalization, validation, tags, content builder) and `adapter.py` (Protocol, MockBackend, HindsightBackend with verified calls or explicit `NotImplementedError`).
3. **0:05–0:07** — Write `core.py` (ingest/check/reevaluate) and `whyguard.py` CLI with exit codes and `--json`.
4. **0:07–0:08** — Create sample inputs; run the CLI; save real JSON to `sample_output/`.
5. **0:08–0:09** — Implement `selftest`; run it until `10/10 PASS`; add `tests/test_smoke.py`.
6. **0:09–0:10** — Write `README.md`, `.env.example`, `.gitignore` (ignore `.env`, `.whyguard/`, `__pycache__/`, `*.pyc`, `.venv/`), `demo/demo_script.sh`. Run `demo_script.sh` and paste real output into README. `git init`, `git add -A`, `git commit -m "WhyGuard: rationale memory with Hindsight"`.

## 12. README requirements (exact sections)
1. Title + one-line pitch
2. Problem (WhyGuard statement, 3–4 lines)
3. How it works (short architecture, mention retain/recall/reflect)
4. Hindsight integration (what WhyGuard stores, what it queries, why memory is required)
5. Setup (`python -m venv .venv`, activate, `pip install -r requirements.txt`)
6. Run commands (the four CLI commands, real output)
7. Sample input / output paths
8. Mock vs real backend (`WHYGUARD_MODE`, env vars, how to start local server — only if verified)
9. Demo video link placeholder: `[Demo video](YOUR_VIDEO_URL)` and note "replace before submission"
10. Limitations (honest, 2–3 bullets: e.g., in-process mock store, no auth, dedup by content hash only)
11. Links: Hindsight GitHub, Hindsight docs, Vectorize agent memory page
12. License: MIT

## 13. requirements.txt
List only third-party packages actually imported. Expected: `hindsight-client` (if used by adapter) and nothing else for core (use stdlib only: `argparse`, `json`, `hashlib`, `datetime`, `pathlib`, `re`, `subprocess`, `sys`, `os`, `tempfile`, `unittest`). Do not list stdlib modules. If you add any package, pin `>=` a version you verified installed.

## 14. Definition of Done (verify each; report PASS/FAIL)
- [ ] Exact file tree in Section 5 exists
- [ ] `python whyguard.py selftest` prints `SELFTEST: 10/10 PASS`
- [ ] `ingest`, `check` (safe + risk), `reevaluate` (obsolete) all run and produce valid JSON
- [ ] `sample_output/*.json` are real captured outputs
- [ ] `NO_RATIONALE` path exits 2; invalid input exits 4; backend-down in hindsight mode exits 3
- [ ] No secrets, no `.env`, no absolute local paths, no `TODO` in shipped paths
- [ ] No occurrence of "hackathon" in repo
- [ ] `NOTES_hindsight_api.md` contains only verified facts with sources, or explicit `UNVERIFIED:`
- [ ] README has all 12 sections with real output
- [ ] `git status` clean after commit; `.env` and `.whyguard/` ignored
- [ ] Final report lists: files, commands run, selftest result, DoD PASS/FAIL, and exact push command

## 15. Final output format (your last message)
```
FILES: <list>
COMMANDS_RUN: <list with exit codes>
SELFTEST: <output line>
SAMPLE_OUTPUT_VERIFIED: yes/no
DOD: <12 lines PASS/FAIL>
UNVERIFIED: <list or none>
NEXT: git remote add origin <url> && git push -u origin main
```
No prose beyond this block.

# WhyGuard

*The memory that knows why your code exists, and when that reason no longer holds.*

## 2. Problem
Critical safeguards in codebases—timeouts, retry backoffs, cache caps—often outlive the context behind them. Engineers reviewing a pull request see *what* the code does, not *why* it was written or what incident constraint it protects. Without durable rationale memory, well-intentioned refactors silently reintroduce outages, while obsolete constraints linger long after infrastructure changes.

## 3. How it works
```
CLI (whyguard.py)
  └─ wg/core.py        ingest / check / reevaluate orchestration
       └─ wg/adapter.py   MemoryBackend interface (retain / recall / reflect)
            ├─ HindsightBackend  (real, used only when verified & available)
            └─ MockBackend       (deterministic, offline, default)
  └─ wg/schema.py      validation + path/tag normalization
```
- **retain**: Stores structured code rationales with normalized `repo:whyguard`, `file:<path>`, `fn:<name>`, `type:rationale`, and `hash:<sha256[:12]>` tags.
- **recall**: Retrieves relevant rationales for a target file and proposed change or new fact.
- **reflect**: Evaluates whether a proposed change risks breaking stored constraints (`SAFE`, `RISK`, `RE_EVALUATE`, `NO_RATIONALE`) or whether a new fact invalidates the rationale (`STILL_VALID`, `OBSOLETE`, `UNCERTAIN`, `NO_RATIONALE`).

## 4. Hindsight integration
- **What WhyGuard stores**: File path, function name, incident/design reason, operational constraint, source reference, author, and `review_after` date.
- **What WhyGuard queries**: File-scoped and function-scoped tags (`file:<normalized_file>`, `fn:<function>`) plus keyword overlap against stored reasons and constraints.
- **Why memory is required**: Static AST linters only inspect code syntax; agent memory preserves the external operational context (postmortems, gateway limits, incident constraints) and supports re-evaluating that context as architecture evolves.

## 5. Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
Core WhyGuard uses the Python standard library only and runs offline out of the box.

## 6. Run commands
```bash
python3 whyguard.py ingest --input sample_input/rationales.json --json
python3 whyguard.py check --file payments/retry.py --change-file sample_input/proposed_change.txt --json
python3 whyguard.py reevaluate --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout." --json
python3 whyguard.py selftest
```

Real captured output (run on `MockBackend`):
```text
backend=mock (hindsight unavailable: hindsight-client package is not installed)
{
  "ingested": 2,
  "updated": 0,
  "deduped": 0,
  "total": 2,
  "items": [
    {
      "file": "payments/retry.py",
      "function": "calculate_backoff",
      "status": "ingested",
      "id": "mock-02e7e0341107"
    },
    {
      "file": "auth/token_cache.py",
      "function": "cache_ttl",
      "status": "ingested",
      "id": "mock-bc03ab3bb056"
    }
  ],
  "backend": "mock"
}
```

`check --file payments/retry.py --change-file sample_input/proposed_change.txt --json`:
```json
{
  "file": "payments/retry.py",
  "function": "calculate_backoff",
  "verdict": "RISK",
  "reason": "Proposed change may violate the stored constraint on this code.",
  "evidence": [
    {
      "id": "mock-02e7e0341107",
      "text": "File: payments/retry.py\nFunction: calculate_backoff\nReason: Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.\nConstraint: Total wait must stay under 30s to avoid checkout timeout.\nSource: INC-4421 postmortem\nAuthor: jane.doe@example.com\nReview-After: 2025-06-01",
      "tags": [
        "repo:whyguard",
        "file:payments/retry.py",
        "fn:calculate_backoff",
        "type:rationale",
        "hash:e51edf70eabd"
      ],
      "metadata": {
        "file": "payments/retry.py",
        "function": "calculate_backoff",
        "reason": "Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.",
        "constraint": "Total wait must stay under 30s to avoid checkout timeout.",
        "source": "INC-4421 postmortem",
        "author": "jane.doe@example.com",
        "review_after": "2025-06-01"
      }
    }
  ],
  "stale": true,
  "backend": "mock"
}
```

`reevaluate --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout." --json`:
```json
{
  "file": "payments/retry.py",
  "fact": "Payment gateway migrated to provider with 60s timeout.",
  "still_valid": false,
  "verdict": "OBSOLETE",
  "explanation": "New fact indicates the original constraint or dependency no longer applies.",
  "evidence": [
    {
      "id": "mock-02e7e0341107",
      "text": "File: payments/retry.py\nFunction: calculate_backoff\nReason: Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.\nConstraint: Total wait must stay under 30s to avoid checkout timeout.\nSource: INC-4421 postmortem\nAuthor: jane.doe@example.com\nReview-After: 2025-06-01",
      "tags": [
        "repo:whyguard",
        "file:payments/retry.py",
        "fn:calculate_backoff",
        "type:rationale",
        "hash:e51edf70eabd"
      ],
      "metadata": {
        "file": "payments/retry.py",
        "function": "calculate_backoff",
        "reason": "Exponential backoff added after incident INC-4421 to avoid thundering herd on the payment gateway.",
        "constraint": "Total wait must stay under 30s to avoid checkout timeout.",
        "source": "INC-4421 postmortem",
        "author": "jane.doe@example.com",
        "review_after": "2025-06-01"
      }
    }
  ],
  "backend": "mock"
}
```

`selftest`:
```text
SELFTEST: 10/10 PASS
```

## 7. Sample input / output paths
- `sample_input/rationales.json`
- `sample_input/proposed_change.txt`
- `sample_output/check_safe.json`
- `sample_output/check_risk.json`
- `sample_output/reevaluate_obsolete.json`

## 8. Mock vs real backend
- `WHYGUARD_MODE=mock`: Forces the deterministic offline `MockBackend` (stores memories in `.whyguard/mock_store.json`).
- `WHYGUARD_MODE=hindsight`: Requires `hindsight-client` and `HINDSIGHT_API_LLM_API_KEY`; exits with code `3` if unavailable (unless `WHYGUARD_ALLOW_FALLBACK=1`).
- Unset (default): Checks Hindsight availability and falls back to `MockBackend` with a stderr diagnostic when unavailable.
- See `NOTES_hindsight_api.md` for local SDK verification status.

## 9. Demo video
[Demo video](YOUR_VIDEO_URL) *(replace before submission)*

## 10. Limitations
- `MockBackend` uses an in-process JSON file store (`.whyguard/mock_store.json`) and deterministic keyword rules rather than semantic LLM reflection.
- `HindsightBackend` SDK calls are marked `UNVERIFIED` because `hindsight-client` and `hindsight-api` were not installed in the build environment.
- Deduplication relies on SHA-256 content hashes of the normalized rationale fields.

## 11. Links
- Hindsight GitHub: https://github.com/vectorize-io/hindsight
- Hindsight Docs: https://hindsight.vectorize.io/
- Vectorize Agent Memory: https://vectorize.io/what-is-agent-memory

## 12. License
MIT

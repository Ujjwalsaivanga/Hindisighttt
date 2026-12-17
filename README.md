# WhyGuard

*The memory that knows why your code exists, and when that reason no longer holds.*

## 2. Problem
Critical safeguards in codebases—timeouts, retry backoffs, cache limits, idempotency windows—often outlive the context behind them. Engineers reviewing a diff see *what* the code does, not *why* it was written or which outage constraint it enforces. Without durable rationale memory, routine refactors reintroduce incidents, while outdated constraints persist after the underlying dependencies change.

## 3. How it works
```
CLI (whyguard.py) / HTTP API (wg/server.py) / Pre-commit Hook (wg/hooks.py)
  └─ wg/core.py          ingest / check / check-diff / reevaluate / why
       └─ wg/adapter.py  MemoryBackend Protocol (retain / recall / reflect)
            ├─ HindsightBackend  (real Hindsight SDK: hindsight-client==1.3.2)
            └─ MockBackend       (deterministic, offline via wg/store.py)
  └─ wg/schema.py        validation, path/tag normalization, stable IDs
```
- **retain**: Stores structured code rationales with normalized `repo:<repo>`, `file:<file>`, `fn:<function>`, `type:rationale`, `status:<status>`, and `hash:<sha256[:12]>` tags.
- **recall**: Retrieves matching rationales by `file:` / `fn:` tag overlap and query relevance.
- **reflect**: Evaluates whether a proposed change risks breaking stored constraints (`SAFE`, `RISK`, `RE_EVALUATE`, `NO_RATIONALE`) or whether a new operational fact invalidates the rationale (`STILL_VALID`, `OBSOLETE`, `UNCERTAIN`, `NO_RATIONALE`).

## 4. Hindsight integration
- **What is stored**: Rationale ID, repository, normalized file path, function name, line range, design/incident reason, operational constraint, source reference, author, creation timestamp, `review_after` date, `related` rationale IDs, and status.
- **What is queried**: `Hindsight.recall` queries by `bank_id` and `tags=["file:<normalized_file>"]` (`tags_match="all"`); `Hindsight.reflect` evaluates structured change/fact prompts against the bank's retained memories.
- **Why memory is required**: Static AST checks see syntax, not operational history. Agent memory retains external incident context and supports re-evaluating constraints as infrastructure evolves.

Snippet from `wg/adapter.py`:
```python
    def retain(self, content: str, metadata: dict, tags: list[str], context: str) -> str:
        norm_tags = normalize_tags(tags)
        doc_id = str(metadata.get("id") or "") or None
        resp = self.client.retain(
            bank_id=self.bank_id,
            content=content,
            context=context,
            document_id=doc_id,
            metadata=_encode_hindsight_metadata(metadata),
            tags=norm_tags,
        )
        return str(doc_id or resp.operation_id or f"hindsight-{self.bank_id}-{resp.items_count}")
```

## 5. Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
Core WhyGuard CLI and HTTP server run with Python's standard library only; `hindsight-client>=1.3.2` enables the live Hindsight backend.

## 6. Run commands
All seven CLI commands with real captured output (`--backend mock`):

```bash
$ python3 whyguard.py ingest --backend mock --input sample_input/rationales.json --json
{
  "ingested": 3,
  "updated": 1,
  "deduped": 0,
  "total": 4,
  "items": [
    {
      "id": "whyguard-calculate_backoff-a1b2c3d4",
      "file": "payments/retry.py",
      "function": "calculate_backoff",
      "status": "ingested"
    },
    {
      "id": "whyguard-cache_ttl-151a8019",
      "file": "auth/token_cache.py",
      "function": "cache_ttl",
      "status": "ingested"
    },
    {
      "id": "whyguard-dedupe_window-99c229b8",
      "file": "orders/idempotency.py",
      "function": "dedupe_window",
      "status": "ingested"
    },
    {
      "id": "whyguard-dedupe_window-02a96560",
      "file": "orders/idempotency.py",
      "function": "dedupe_window",
      "status": "updated"
    }
  ],
  "backend": "mock"
}
```

```bash
$ python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/proposed_change.txt
[RISK] payments/retry.py (stale=True, backend=mock): Proposed change may violate the stored constraint on this code.
```

```bash
$ python3 whyguard.py check --backend mock --file payments/retry.py --diff-file sample_input/diff.patch
[RISK] payments/retry.py (stale=True, backend=mock): Proposed change may violate the stored constraint on this code.
```

```bash
$ python3 whyguard.py reevaluate --backend mock --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout."
[OBSOLETE] payments/retry.py (still_valid=False, backend=mock): New fact indicates the original constraint or dependency no longer applies.
```

```bash
$ python3 whyguard.py why --backend mock orders/idempotency.py
[CONFLICT] orders/idempotency.py (stale=False, backend=mock)
  - id=whyguard-dedupe_window-99c229b8 fn=dedupe_window:15-42 status=active
    reason: Preserve idempotency keys long enough to absorb retried checkout requests.
    constraint: Dedupe window must be at least 10 minutes.
    source: checkout retry review
  - id=whyguard-dedupe_window-02a96560 fn=dedupe_window:15-42 status=active
    reason: Keep Redis idempotency cache bounded under peak order bursts.
    constraint: Dedupe window must not exceed 5 minutes.
    source: cache capacity audit
  related: whyguard-calculate_backoff-a1b2c3d4
  CONFLICT: Contradicting constraints on dedupe_window: 'Dedupe window must be at least 10 minutes.' vs 'Dedupe window must not exceed 5 minutes.'
```

```bash
$ python3 whyguard.py install-hook
Pre-commit hook installed: .git/hooks/pre-commit
```

```bash
$ python3 whyguard.py serve --backend mock --port 8765
WhyGuard HTTP API listening on http://127.0.0.1:8765 (backend=mock)
```

```bash
$ python3 whyguard.py selftest --backend mock
SELFTEST: 15/15 PASS
```

## 7. Sample input / output paths
- `sample_input/rationales.json`
- `sample_input/proposed_change.txt`
- `sample_input/benign_change.txt`
- `sample_input/diff.patch`
- `sample_output/check_safe.json`
- `sample_output/check_risk.json`
- `sample_output/reevaluate_obsolete.json`
- `sample_output/why_conflict.json`

## 8. Mock vs Hindsight matrix
| Capability | `--backend mock` (offline) | `--backend hindsight` (live server) |
|---|---|---|
| Storage (`retain`) | Atomic locked JSON store (`.whyguard/store.json`) | Remote Hindsight bank via `Hindsight.retain` |
| Retrieval (`recall`) | Tag (`file:`, `fn:`) + keyword overlap scoring | Semantic + tag retrieval via `Hindsight.recall` |
| Reasoning (`reflect`) | Deterministic keyword rules | LLM-backed bank reflection via `Hindsight.reflect` |
| `auto` selection | Always used when server or key is unavailable (stderr note) | Selected automatically when health check passes within 2s |
| Failure mode | Offline; corrupt store backed up automatically | Exits `3` when missing credentials or unreachable server |
| Tests & `selftest` | Full offline coverage (`15/15 PASS`, 14 unittest cases) | `HindsightBackend` SDK calls verified against `1.3.2` |

## 9. Demo video
[Demo video](YOUR_VIDEO_URL)

## 10. Limitations
- `line_range` metadata is advisory and not enforced via AST symbol matching.
- Conflict detection uses heuristic numeric bound parsing (`must be at least` vs `must not exceed`) rather than full SMT or LLM constraint solving.
- The stdlib HTTP API binds locally (`127.0.0.1:8765` by default) without built-in authentication.
- `MockBackend` uses a single-machine JSON store (`.whyguard/store.json`) and keyword reflection rules when a live Hindsight server is absent.

## 11. Roadmap
- AST-based call-graph expansion in `why` to trace callers of guarded functions.
- Read-only HTML dashboard at `GET /` for browsing active and conflicting rationales.
- Automated CI workflow running unit, HTTP API, and hook integration tests on pull requests.

## 12. Links
- Hindsight GitHub: https://github.com/vectorize-io/hindsight
- Hindsight Docs: https://hindsight.vectorize.io/
- Vectorize Agent Memory: https://vectorize.io/what-is-agent-memory

## 13. License
MIT

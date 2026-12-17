# How I Used Hindsight to Expire Old Code Safeguards

A retry loop got cut from thirty seconds to five because the diff looked cleaner and nobody in the review thread remembered incident INC-4421. The change passed unit tests and shipped, and the payment gateway took the full burst that the backoff was written to absorb.

## The Problem in Concrete Terms

Engineers and coding agents inspect code through what is visible in the repository: syntax, types, tests, and recent diffs. What is missing from the file is the external reason a strange constant or defensive branch exists in the first place. A capped cache TTL from an auth outage review or a backoff window from a postmortem lives in incident docs, Slack threads, or someone's head.

The flip side hurts just as much. When infrastructure changes—a payment provider doubles its timeout or a downstream limit is raised—old safeguards keep enforcing constraints that no longer apply. Teams either break invariants they did not know existed, or carry dead defensive rules forever because nobody dares delete them. I built WhyGuard to give code rationales durable memory, check proposed changes against those memories before merge, and surface when new facts make an old constraint obsolete.

## How the System Hangs Together

WhyGuard exposes a CLI (`whyguard.py`), a stdlib HTTP API (`wg/server.py`), and a git pre-commit hook (`wg/hooks.py`). Every interface delegates to orchestration in `wg/core.py`, which talks to memory strictly through a three-method protocol in `wg/adapter.py`:

```text
CLI (whyguard.py) / HTTP API (wg/server.py) / Pre-commit Hook (wg/hooks.py)
  └─ wg/core.py          ingest / check / check-diff / reevaluate / why
       └─ wg/adapter.py  MemoryBackend Protocol (retain / recall / reflect)
            ├─ HindsightBackend  (real Hindsight SDK: hindsight-client==1.3.2)
            └─ MockBackend       (deterministic, offline via wg/store.py)
  └─ wg/schema.py        validation, path/tag normalization, stable IDs
```

Separating orchestration from storage keeps `wg/core.py` and `wg/server.py` independent of the backend SDK. Only `wg/adapter.py` imports `hindsight_client`, and it does so lazily inside `HindsightBackend.__init__`.

## The Core Technical Story: Every Reason Has a Lifespan

Storing a design rationale is the easy part; knowing when that rationale expires is what makes memory useful in production. Most documentation systems treat architecture notes as write-once artifacts. Codebases do not stand still, so any safeguard tied to an external timeout, quota, or vendor behavior has a finite lifespan.

In WhyGuard, a rationale carries more than prose. Under the v2 schema in `wg/schema.py`, each record stores normalized metadata: `id`, `repo`, `file`, `function`, `line_range`, `reason`, `constraint`, `source`, `author`, `created_at`, `review_after`, `related`, and `status`. When a team feeds a new operational fact into `whyguard.py reevaluate`, WhyGuard recalls the file's stored rationales and asks `reflect` whether the original constraint still holds. If a payment gateway migrates to a 60-second timeout, the verdict flips from valid to `OBSOLETE` instead of forcing engineers to obey a 30-second ceiling tied to the old provider.

Two supporting mechanics reinforce that lifecycle. First, any recalled evidence whose `review_after` date is earlier than the current UTC date sets `stale: true` on check responses without suppressing the verdict. Second, when two active rationales on the same file and function specify contradicting numeric bounds—such as one rule requiring at least 10 minutes and another capping at 5 minutes—`whyguard.py why` flags `CONFLICT` and exits with code `5`.

## Code-Backed Walkthrough

Every rationale enters memory with normalized tags (`repo:<repo>`, `file:<file>`, `fn:<function>`, `type:rationale`, `status:<status>`, and a 12-character SHA-256 content hash `hash:<sha256[:12]>`). In `wg/adapter.py`, `HindsightBackend.retain` forwards the structured document and stringified metadata directly to the verified `hindsight-client==1.3.2` API:

```python
# wg/adapter.py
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

Before a diff or inline change is approved, `wg/core.py` normalizes the target file path, rejects path traversal or binary inputs, and scopes retrieval strictly to that file tag. On the Hindsight adapter side, `recall` enforces `tags_match="all"` when tags are present so rationales for unrelated files do not leak into the evidence list:

```python
# wg/adapter.py
    def recall(self, query: str, tags: list[str], budget: str = "high") -> list[dict]:
        norm_tags = normalize_tags(tags)
        resp = self.client.recall(
            bank_id=self.bank_id,
            query=query,
            tags=norm_tags or None,
            tags_match="all" if norm_tags else "any",
            budget=budget,
        )
```

Because `reflect` returns free-form prose (and in `hindsight-client==1.3.2`, `ReflectResponse.text` is markdown), WhyGuard never trusts raw output blindly. In `wg/core.py`, `_parse_check_verdict` strips markdown formatting, matches strict word-boundary enum tokens, caps explanations at 400 characters, and falls back to `RE_EVALUATE` while logging `raw_answer` to stderr if no token appears:

```python
# wg/core.py
def _parse_check_verdict(raw_answer: str, stderr: Any = None) -> tuple[str, str]:
    err = stderr or sys.stderr
    cleaned = _strip_markdown(raw_answer)
    upper = cleaned.upper()

    if re.search(r"\bSAFE(?:\s+TO\s+CHANGE)?\b", upper):
        verdict = "SAFE"
    elif re.search(r"\bRISK\b", upper):
        verdict = "RISK"
    elif re.search(r"\bRE[-_]?EVALUATE\b", upper):
        verdict = "RE_EVALUATE"
    else:
        verdict = "RE_EVALUATE"
        print(f"verdict_parse_fallback raw_answer={raw_answer!r}", file=err)
```

Backend selection in `wg/adapter.py` enforces explicit failure boundaries. When `--backend hindsight` is requested and either credentials or a reachable server are absent, WhyGuard exits with code `3`; in `auto` mode it logs the reason to stderr and switches to `MockBackend`:

```python
# wg/adapter.py
    if selected == "hindsight":
        ok, reason = HindsightBackend.health_check(timeout=2.0)
        if ok:
            return HindsightBackend()
        if fallback_allowed:
            print(f"backend=mock (hindsight unavailable: {reason})", file=err)
            return MockBackend(store_path=store_path, stderr=err)
        raise BackendUnavailableError(f"Hindsight backend unavailable: {reason}")

    if selected == "auto":
        ok, reason = HindsightBackend.health_check(timeout=2.0)
        if ok:
            return HindsightBackend()
        print(f"backend=mock (hindsight unavailable: {reason})", file=err)
        return MockBackend(store_path=store_path, stderr=err)
```

## Real Before/After Interaction

After ingesting `sample_input/rationales.json` with `--backend mock`, checking a benign rename (`sample_input/benign_change.txt`) on `payments/retry.py` leaves the 30-second constraint intact and outputs `SAFE` alongside `"stale": true` (from `sample_output/check_safe.json`, with the `evidence` array omitted for brevity) because `review_after` (`2025-06-01`) is in the past:

```json
{
  "file": "payments/retry.py",
  "function": "calculate_backoff",
  "verdict": "SAFE",
  "reason": "Proposed change appears benign and does not affect stored constraints.",
  "stale": true,
  "backend": "mock"
}
```

Checking `sample_input/proposed_change.txt`—which lowers max sleep from 30s to 5s and removes jitter—flips the verdict to `RISK` (`sample_output/check_risk.json`):

```json
{
  "file": "payments/retry.py",
  "function": "calculate_backoff",
  "verdict": "RISK",
  "reason": "Proposed change may violate the stored constraint on this code.",
  "stale": true,
  "backend": "mock"
}
```

Checking an unguarded file exits with code `2` and emits `NO_RATIONALE`. Once the gateway changes, running `reevaluate` with `"Payment gateway migrated to provider with 60s timeout."` yields `OBSOLETE` (`sample_output/reevaluate_obsolete.json`):

```json
{
  "file": "payments/retry.py",
  "fact": "Payment gateway migrated to provider with 60s timeout.",
  "still_valid": false,
  "verdict": "OBSOLETE",
  "explanation": "New fact indicates the original constraint or dependency no longer applies.",
  "backend": "mock"
}
```

## Lessons Learned

First, separating `retain`, `recall`, and `reflect` behind a strict protocol made the offline testing surface reliable. Every CLI command, the stdlib HTTP API, and the idempotent pre-commit hook run in `whyguard.py selftest` (`15/15 PASS`) and `unittest` (`14` test cases) with deterministic outputs.

Second, trusting raw reflection prose in a CI gate or git hook is fragile. Strict word-boundary regex parsing with an explicit `RE_EVALUATE` or `UNCERTAIN` fallback ensures malformed LLM responses never become accidental `SAFE` approvals.

Third, honesty about verification boundaries matters. We installed `hindsight-client==1.3.2` and verified `Hindsight`, `retain`, `recall`, `reflect`, `get_version`, and all response models via `inspect.signature` in `NOTES_hindsight_api.md`. However, the `hindsight-api` server CLI and `HINDSIGHT_API_LLM_API_KEY` are absent in the local environment (`VERIFICATION.md`), so live server round-trips remain untested end to end and all verified CLI outputs carry `"backend": "mock"`. Conflict detection is also heuristic—it compares numeric bounds in `"must be at least"` and `"must not exceed"` phrases—and `line_range` metadata is advisory rather than AST-enforced.

## Where Hindsight Fits

Bolted-on vector search only finds text chunks that look similar to a query; it cannot reason about whether a new operational fact invalidates an old safeguard. Hindsight treats memory as a first-class system with structured tagging on `retain`, scoped filtering on `recall`, and synthesis on `reflect`—the exact primitives code rationale memory needs. You can explore the upstream engine in the [Hindsight GitHub repository](https://github.com/vectorize-io/hindsight), check the API workflows in the [Hindsight documentation](https://hindsight.vectorize.io/), or read the concepts behind it in [Vectorize's guide to agent memory](https://vectorize.io/what-is-agent-memory).

Repo: [WhyGuard on GitHub](https://github.com/Ujjwalsaivanga/Hindisighttt)
[Demo](YOUR_VIDEO_URL)

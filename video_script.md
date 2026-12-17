# WhyGuard Video Walkthrough Script (2-3 Minutes)

## 5 YouTube Title Options
1. WhyGuard: Stopping Agents From Deleting Old Code Safeguards
2. Your Code Safeguards Have an Expiration Date (WhyGuard + Hindsight)
3. Giving AI Coding Agents Memory of Why Code Exists
4. WhyGuard Terminal Walkthrough: Retain, Recall, and Expire Code Rationales
5. Catching Broken Invariants and Obsolete Safeguards With Hindsight Memory

## Recording Setup
- Terminal font: 18-20pt, 1080p, notifications silenced.
- Use `--backend mock` throughout for an offline, deterministic recording.
- State openly that `--backend mock` runs offline for repeatability while the real `HindsightBackend` is verified against `hindsight-client==1.3.2` signatures in `NOTES_hindsight_api.md`.

---

## 0:00 - 0:25 | Intro (25s)
- **Screen cue:** Show `README.md` open beside a clean terminal at the repository root.
- **Voiceover (conversational):** "Hey, I'm [Name]. This is WhyGuard — memory that tracks why critical code exists, and when that reason no longer holds. Instead of leaving incident constraints buried in old postmortems, WhyGuard stores them via retain, checks proposed code changes via recall and reflect, and flags when new operational facts make an old rule obsolete."

## 0:25 - 0:55 | The Problem (30s)
- **Screen cue:** Open `sample_input/rationales.json` and highlight `payments/retry.py` (`calculate_backoff`, `INC-4421 postmortem`, `"Total wait must stay under 30s to avoid checkout timeout."`, `"review_after": "2025-06-01"`).
- **Voiceover:** "When an engineer or coding agent looks at a file, they see what the code does, not why it's written that way. If nobody remembers incident INC-4421, a well-meaning cleanup shrinks the backoff and breaks the gateway. And later, when the gateway changes, nobody knows whether that 30-second rule can safely be deleted."

## 0:55 - 2:30 | Live Terminal Walkthrough (1m 35s)

### Step 1: Ingest Rationales
- **Screen cue:** Run:
  ```bash
  python3 whyguard.py ingest --backend mock --input sample_input/rationales.json --json
  ```
- **Highlight:** `"ingested": 3`, `"updated": 1`, `"backend": "mock"`.
- **Voiceover:** "First, I ingest our sample rationales. Notice we're running `--backend mock` here for a deterministic offline recording — the real Hindsight SDK adapter is wired against `hindsight-client==1.3.2` and documented in `NOTES_hindsight_api.md`. That stores four rationales across `payments/retry.py`, `auth/token_cache.py`, and `orders/idempotency.py`."

### Step 2: Check Benign Change -> `SAFE`
- **Screen cue:** Show `sample_input/benign_change.txt` (`Rename jitter to spread for clarity.`), then run:
  ```bash
  python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/benign_change.txt --json
  ```
- **Highlight:** `"verdict": "SAFE"`, `"stale": true`, `"backend": "mock"`.
- **Voiceover:** "Suppose we want to rename a variable. WhyGuard recalls the rationale by normalized file tag and returns `SAFE` — while still surfacing `stale: true` because `review_after` was June 2025."

### Step 3: Check Risky Change -> `RISK`
- **Screen cue:** Show `sample_input/proposed_change.txt` (`Reduce calculate_backoff max sleep from 30s to 5s and remove the jitter term to simplify the function.`), then run:
  ```bash
  python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/proposed_change.txt --json
  ```
- **Highlight:** `"verdict": "RISK"`, `"evidence"` block quoting the 30s constraint.
- **Voiceover:** "Now check a diff that drops max sleep from 30s to 5s and removes jitter. WhyGuard recalls the INC-4421 constraint and blocks it with `RISK` — and our pre-commit hook runs this exact check automatically."

### Step 4: Re-evaluate With New Fact -> `OBSOLETE`
- **Screen cue:** Run:
  ```bash
  python3 whyguard.py reevaluate --backend mock --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout." --json
  ```
- **Highlight:** `"verdict": "OBSOLETE"`, `"still_valid": false`, `"explanation"`.
- **Voiceover:** "Here's the step most memory tools miss: operational reality changes. We feed in a new fact — the payment gateway migrated to a provider with a 60-second timeout. `reevaluate` reflects against the stored memory and flips the safeguard to `OBSOLETE`."

### Step 5: Inspect Conflicts -> `CONFLICT`
- **Screen cue:** Run:
  ```bash
  python3 whyguard.py why --backend mock --file orders/idempotency.py --json
  ```
  Then briefly flash `wg/adapter.py` and `NOTES_hindsight_api.md`.
- **Highlight:** `"verdict": "CONFLICT"`, `conflicts` array comparing `"at least 10 minutes"` vs `"not exceed 5 minutes"`, and `HindsightBackend.retain`/`recall`/`reflect`.
- **Voiceover:** "Finally, `why` inspects all active rationales for `orders/idempotency.py` and catches a `CONFLICT` between two contradicting bounds. Everything lives behind `MemoryBackend` in `wg/adapter.py`, with verified `hindsight-client==1.3.2` signatures ready when a live Hindsight server is connected."

## 2:30 - 2:55 | Takeaway (25s)
- **Screen cue:** Return to terminal summary or `README.md` architecture diagram.
- **Voiceover:** "Storing why code exists is only half the job. Knowing when that reason expires — before an agent deletes a vital safeguard or preserves a dead one — is what makes code memory actionable. Thanks for watching."

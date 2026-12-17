#!/usr/bin/env bash
set -uo pipefail

python3 whyguard.py ingest --backend mock --input sample_input/rationales.json --json
echo "EXIT=$?"

python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/benign_change.txt --json
echo "EXIT=$?"

python3 whyguard.py check --backend mock --file payments/retry.py --change-file sample_input/proposed_change.txt --json
echo "EXIT=$?"

python3 whyguard.py check --backend mock --file payments/retry.py --diff-file sample_input/diff.patch --json
echo "EXIT=$?"

python3 whyguard.py reevaluate --backend mock --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout." --json
echo "EXIT=$?"

python3 whyguard.py why --backend mock orders/idempotency.py --json
echo "EXIT=$?"

python3 whyguard.py selftest --backend mock
echo "EXIT=$?"

#!/usr/bin/env bash
set -euo pipefail

python3 whyguard.py ingest --input sample_input/rationales.json --json
python3 whyguard.py check --file payments/retry.py --change "rename variable for clarity" --json
python3 whyguard.py check --file payments/retry.py --change-file sample_input/proposed_change.txt --json
python3 whyguard.py reevaluate --file payments/retry.py --fact "Payment gateway migrated to provider with 60s timeout." --json
python3 whyguard.py selftest

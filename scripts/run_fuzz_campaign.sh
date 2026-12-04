#!/usr/bin/env bash
set -euo pipefail

# Stepped max_len fuzzing campaign with incremental fuzz.dict harvesting.
# Usage: caffeinate -i bash scripts/run_fuzz_campaign.sh

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Format: "max_len:duration_seconds:optional_fuzz_filter"
STAGES=(
    "4:300:"
    "64:600:"
    "128:600:"
    "512:1200:"
    "1024:1200:"
    "4096:3600:"
    "16384:3600:"
    "65536:1200:"
    "262144:1200:"
    "1048576:1200:fuzz_spamguard|fuzz_builders|fuzz_json_and_retry_after|fuzz_pydantic_models"
    "2000000:1200:fuzz_spamguard|fuzz_builders|fuzz_json_and_retry_after|fuzz_pydantic_models"
)

harvest_recommended_dict() {
    python scripts/harvest_fuzzer_dict.py --write --logs-dir logs
}

# Seed dictionary before stage 1
python scripts/harvest_fuzzer_dict.py --write

for stage in "${STAGES[@]}"; do
    IFS=":" read -r max_len duration filter <<< "$stage"
    echo "=================================================================="
    echo "🚀 Stage: max_len=${max_len}, duration=${duration}s, filter='${filter:-ALL}'"
    echo "=================================================================="

    FUZZ_FILTER="$filter" bash manage.sh fuzz_all "$duration" \
        -use_value_profile=1 \
        -max_len="$max_len" \
        -shrink=1

    harvest_recommended_dict
done

echo "✅ Full stepped max_len fuzzing campaign complete!"

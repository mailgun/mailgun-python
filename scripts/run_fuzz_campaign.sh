#!/usr/bin/env bash
set -euo pipefail

# Stepped max_len fuzzing campaign with incremental fuzz.dict harvesting.
# Usage: caffeinate -i bash scripts/run_fuzz_campaign.sh

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Format: "max_len:duration_seconds:optional_fuzz_filter"
STAGES=(
    "4:180:"
    "64:300:"
    "128:600:"
    "512:600:"
    "1024:600:"
    "4096:900:"
    "16384:600:"
    "65536:300:"
    "262144:180:"
    "1048576:120:fuzz_spamguard|fuzz_builders|fuzz_json_and_retry_after|fuzz_pydantic_models"
    "2000000:120:fuzz_spamguard|fuzz_builders|fuzz_json_and_retry_after|fuzz_pydantic_models"
)

harvest_recommended_dict() {
    python - <<'PY'
from pathlib import Path
import re

dict_path = Path("tests/fuzz/fuzz.dict")
log_files = sorted(Path("logs").glob("*/fuzz_output.log"))

extracted: list[str] = []
in_block = False
for log_file in log_files:
    for raw_line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if line == "###### Recommended dictionary.":
            in_block = True
            continue
        if line == "###### End of recommended dictionary.":
            in_block = False
            continue
        if in_block and line.startswith('"'):
            token_part = line.split('" # Uses:', 1)[0]
            if not token_part.endswith('"'):
                token_part += '"'
            inner = token_part[1:-1]
            inner = re.sub(
                r"\\([0-7]{3})",
                lambda m: f"\\x{int(m.group(1), 8):02x}",
                inner,
            )
            extracted.append(f'"{inner}"')

if extracted:
    with dict_path.open("a", encoding="utf-8") as fh:
        fh.write("\n" + "\n".join(extracted) + "\n")
print(f"[DICT] Extracted {len(extracted)} recommended entries from {len(log_files)} fuzzer logs.")
PY
    python scripts/harvest_fuzzer_dict.py --write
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

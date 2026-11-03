#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd -- "$PROJECT_DIR"
source "$PROJECT_DIR/scripts/common.sh"
# Preset arguments come first; command-line arguments override them.
exec "$PYTHON_COMMAND" "$PROJECT_DIR/scrape_scirate.py" \
  --range 7 --alpha 1 --manual-file articles_manuels.txt "$@" --categories quant-ph math.QA math-ph cs.CR cs.CL

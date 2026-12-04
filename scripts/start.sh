#!/usr/bin/env sh
set -eu
PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$PROJECT_ROOT"
export PYTHONPATH="$PROJECT_ROOT/.dependencies:$PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m api.main

#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$root"
extra=()
for arg in "$@"; do
    if [[ "$arg" == "--aws" ]]; then extra+=(--extra aws); fi
    if [[ "$arg" == "--cloud" ]]; then extra+=(--extra cloud); fi
    if [[ "$arg" == "--serve" ]]; then extra+=(--extra orders); fi
done
exec uv run ${extra[@]+"${extra[@]}"} --project "$root" --frozen --no-dev python -m dayzero.cli "$@"

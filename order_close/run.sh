#!/bin/sh
set -eu
exec uv run --no-project --python 3.11 --with 'duckdb==2.0.1' python -B "$(dirname "$0")/run.py" "$@"

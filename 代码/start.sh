#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export TELA_DATA_ROOT="${TELA_DATA_ROOT:-/tmp/tela-h3-runtime}"
export TELA_PERSISTENT_ROOTS="${TELA_PERSISTENT_ROOTS:-/mnt/workspace:/mnt/systemDisk:/mnt/data}"
exec python3 "$SCRIPT_DIR/bootstrap.py"

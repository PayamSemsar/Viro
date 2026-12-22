#!/usr/bin/env bash
# Viro launcher for Linux. Creates a local virtual environment on first run.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"

if [ ! -x ".venv/bin/python" ]; then
  echo "Creating virtual environment and installing dependencies (first run only)..."
  if ! "$PYTHON" -m venv .venv; then
    echo "Could not create a virtual environment."
    echo "On Debian/Ubuntu install it first: sudo apt install python3-venv"
    exit 1
  fi
  ./.venv/bin/python -m pip install --upgrade pip
  ./.venv/bin/python -m pip install -r requirements.txt
fi

exec ./.venv/bin/python run.py "$@"

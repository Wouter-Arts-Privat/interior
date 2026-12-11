#!/usr/bin/env bash
# Setup voor macOS (Apple Silicon). Downloadt sd.cpp + llama.cpp (Metal) en de modellen.
set -e
cd "$(dirname "$0")"
echo "=== Interieur Render setup ==="
if [ ! -d .venv ]; then
  PY=$(command -v python3.12 || command -v python3)
  echo "Python omgeving maken met $PY ..."
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -u setup_interieur.py
echo
echo "Setup klaar. Start de app met ./start.sh"

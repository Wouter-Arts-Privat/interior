#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Eerst ./setup.sh draaien!"
  exit 1
fi
exec .venv/bin/python main.py

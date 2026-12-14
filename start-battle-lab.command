#!/bin/zsh
set -e
cd "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
if [[ ! -d web/node_modules ]]; then
  npm --prefix web ci
fi
.venv/bin/python battle_launcher.py --lan "$@"

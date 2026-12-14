#!/bin/zsh
set -e
cd "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
if [[ ! -f web/dist/index.html ]]; then
  npm --prefix web ci
  npm --prefix web run build
fi
.venv/bin/python launcher.py "$@"

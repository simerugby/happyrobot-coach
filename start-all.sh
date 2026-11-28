#!/usr/bin/env bash
# Team 8 (macOS): open several primed Claude sessions at once, one Terminal window each.
#   ./start-all.sh carlos scout      (any roles: companion coach buyers scout carlos nacho)
set -e
cd "$(dirname "$0")"
git pull --rebase
DIR="$(pwd)"
for R in "${@:-carlos}"; do
  if command -v osascript >/dev/null; then
    osascript -e "tell application \"Terminal\" to do script \"cd '$DIR' && claude 'Read context/prompts/$R.md and do it now.'\""
  else
    echo "Open a terminal and run: cd '$DIR' && claude 'Read context/prompts/$R.md and do it now.'"
  fi
done

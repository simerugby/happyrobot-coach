#!/usr/bin/env bash
# Team 8 launcher (macOS / Linux). Usage: ./start.sh <role>   roles: coach | buyers | carlos | nacho
set -e
ROLE="${1:?usage: ./start.sh coach|buyers|carlos|nacho}"
cd "$(dirname "$0")"
git pull --rebase
( command -v open >/dev/null && open https://claude-hackathon-leaderboard.happyrobot.dev/ ) || true
exec claude "Read context/prompts/${ROLE}.md and do it now."

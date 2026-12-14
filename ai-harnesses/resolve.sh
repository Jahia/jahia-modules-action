#!/usr/bin/env bash
# Usage: resolve.sh <harness>
# Prints the absolute directory of the harness, or fails with an error that lists the harnesses
# this repository ships. A harness is a directory beside this script that holds install.sh and run.sh.
set -eo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
HARNESS="${1:-}"

available() {
  local d names=()
  for d in "$ROOT"/*/; do
    if [ -f "$d/install.sh" ] && [ -f "$d/run.sh" ]; then names+=("$(basename "$d")"); fi
  done
  local IFS=,
  echo "${names[*]}" | sed 's/,/, /g'
}

VALID=false
case "$HARNESS" in
  ""|*[!a-z0-9-]*) ;;
  *) if [ -f "$ROOT/$HARNESS/install.sh" ] && [ -f "$ROOT/$HARNESS/run.sh" ]; then VALID=true; fi ;;
esac
if [ "$VALID" != "true" ]; then
  echo "::error title=Unknown harness::harness '$HARNESS' is not one of $(available). Check the harness input of the calling workflow, or the AI_AGENT_HARNESS variable it falls back to." >&2
  exit 1
fi
echo "$ROOT/$HARNESS"

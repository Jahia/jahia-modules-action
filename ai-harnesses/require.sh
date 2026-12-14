#!/usr/bin/env bash
# Usage: require.sh <duty> <harness>...
# Fails unless the harness ai-agent-setup installed in this job (AGENT_HARNESS, claude-code when
# unset) is one of those the duty runs on. A duty that drives a CLI itself calls it first, so an
# organization-wide switch to a harness it is not ported to fails loudly instead of half-running.
set -eo pipefail

DUTY="$1"
shift
HARNESS="${AGENT_HARNESS:-claude-code}"
for SUPPORTED in "$@"; do
  if [ "$HARNESS" = "$SUPPORTED" ]; then exit 0; fi
done
echo "::error title=Unsupported harness::$DUTY runs on $* only, and this job set up harness '$HARNESS' (the harness input of ai-agent-setup, which the reusable workflows resolve from the AI_AGENT_HARNESS variable). Pass harness: $1 to the calling workflow to override the variable."
exit 1

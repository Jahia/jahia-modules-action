#!/usr/bin/env bash
# Phase after-run of the claude-code harness: checks of the finished session, as warnings.
# ../README.md states the contract.
set -o pipefail

# prepare.sh sets CORTEX_MASK_MOD_DIR. The init event lists a mod of --plugin-dir as <name>@inline
# once Claude Code loads it, and the check reads that event alone, because a tool input of the
# model can contain the same text.
if ! grep -m1 '^{"type":"system","subtype":"init"' "$STREAM_FILE" 2>/dev/null \
    | grep -q '"source":"cortex-secret-mask@inline"'; then
  echo "::warning title=No secret mask::the init event of the stream names no cortex-secret-mask, so the session ran with no mask or died before its init event"
fi
# --debug-file also links <dir>/latest to the log, which an upload would copy twice.
rm -f "$LOG_DIR/latest"

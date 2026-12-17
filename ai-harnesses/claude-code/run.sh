#!/usr/bin/env bash
# Phase run of the claude-code harness: one headless session, its stream-json on stdout.
# ../README.md states the contract.
set -eo pipefail

export PATH="$HOME/.local/bin:$PATH"
ARGS=(
  -p "$(cat "$PROMPT_FILE")"
  --allowedTools "${INPUT_CLAUDE_CODE_ALLOWED_TOOLS:-}"
  # log_dir lives outside the working directory, and Claude Code refuses writes outside its
  # sanctioned directories, where a caller's result files may land.
  --add-dir "$LOG_DIR"
  --permission-mode "${INPUT_CLAUDE_CODE_PERMISSION_MODE:-dontAsk}"
  --output-format stream-json
  --verbose
)
[ -n "${INPUT_CLAUDE_CODE_DISALLOWED_TOOLS:-}" ] && ARGS+=(--disallowedTools "$INPUT_CLAUDE_CODE_DISALLOWED_TOOLS")
# --debug alone writes to the config folder of Claude Code, outside the artifact.
[ "${INPUT_CLAUDE_CODE_DEBUG:-false}" = "true" ] && ARGS+=(--debug-file "$LOG_DIR/agent.debug.log")
# --model rather than ANTHROPIC_MODEL: scoped to this invocation, so a later agent of the job does
# not inherit this duty's choice.
[ -n "${AGENT_MODEL:-}" ] && ARGS+=(--model "$AGENT_MODEL")
[ -n "${CORTEX_MASK_MOD_DIR:-}" ] && ARGS+=(--plugin-dir "$CORTEX_MASK_MOD_DIR")
exec claude "${ARGS[@]}"

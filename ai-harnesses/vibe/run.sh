#!/usr/bin/env bash
# Phase run of the vibe harness: one headless session, its streaming output on stdout.
# ../README.md states the contract.
set -eo pipefail

export PATH="$HOME/.local/bin:$PATH"
job_log() { { printf '%s\n' "$*" >&3; } 2>/dev/null || true; }

if [ -z "${VIBE_HOME_TEMPLATE:-}" ] || [ ! -f "$VIBE_HOME_TEMPLATE/config.toml" ]; then
  echo "No VIBE_HOME template in the job environment" >&2
  job_log "::error::No VIBE_HOME template in the job environment — run ai-agent-setup with harness 'vibe' before this action"
  exit 1
fi

# A fresh VIBE_HOME per run: Vibe writes its state back into config.toml, so a shared home would
# leak one run's model or tool lists into the next. The tool policy of the run goes at its end.
RUN_HOME=$(mktemp -d "$RUNNER_TEMP/vibe-home-run.XXXXXX")
cp -R "$VIBE_HOME_TEMPLATE/." "$RUN_HOME/"
# The tool policy: the vibe_tool_permissions fragment alone when given, since both it and the
# translation would declare the same tables twice; else the translation of the Claude Code rules.
if [ -n "${INPUT_VIBE_TOOL_PERMISSIONS:-}" ]; then
  if [ -n "${INPUT_CLAUDE_CODE_ALLOWED_TOOLS:-}" ] || [ -n "${INPUT_CLAUDE_CODE_DISALLOWED_TOOLS:-}" ]; then
    job_log "::notice title=Claude Code tool rules left out::vibe_tool_permissions is set and is the whole tool policy of the run, so the claude_code_allowed_tools and claude_code_disallowed_tools rules are ignored"
  fi
  printf '\n%s\n' "$INPUT_VIBE_TOOL_PERMISSIONS" >> "$RUN_HOME/config.toml"
elif [ -n "${INPUT_CLAUDE_CODE_ALLOWED_TOOLS:-}" ] || [ -n "${INPUT_CLAUDE_CODE_DISALLOWED_TOOLS:-}" ]; then
  # The translator prints nothing on stdout and its reason on stderr when it refuses a rule.
  if ! TOOL_POLICY=$(bash "$(dirname "${BASH_SOURCE[0]}")/tool-policy.sh" 2>&1); then
    printf '%s\n' "$TOOL_POLICY" >&2
    job_log "::error title=Unsupported tool rule::$TOOL_POLICY"
    exit 1
  fi
  [ -z "$TOOL_POLICY" ] || printf '\n%s\n' "$TOOL_POLICY" >> "$RUN_HOME/config.toml"
fi
export VIBE_HOME="$RUN_HOME"

ARGS=(--prompt-file "$PROMPT_FILE" --output streaming --output-dir "$LOG_DIR" --trust)
# ai-agent-run stops the session at BUDGET_MINUTES; --time-limit asks Vibe to close it itself a
# minute earlier, so the end is orderly whenever Vibe honours it.
if [ -n "${BUDGET_MINUTES:-}" ]; then
  LIMIT=$((BUDGET_MINUTES * 60 - 60))
  if [ "$LIMIT" -lt 30 ]; then LIMIT=30; fi
  ARGS+=(--time-limit "$LIMIT")
fi
# --model rather than active_model: scoped to this invocation; the template's active model, the
# one of the job's complexity tier, answers when the caller names none.
[ -n "${AGENT_MODEL:-}" ] && ARGS+=(--model "$AGENT_MODEL")
exec vibe "${ARGS[@]}"

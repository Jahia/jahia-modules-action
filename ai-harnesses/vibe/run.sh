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
  HARNESS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  # The translator writes the TOML on stdout, the Bash rules to the hook's file, and on stderr
  # the reason of a refusal or the rules it leaves out.
  export VIBE_BASH_RULES_FILE="$RUN_HOME/bash-rules.json"
  if ! TOOL_POLICY=$(bash "$HARNESS_DIR/tool-policy.sh" 2> "$RUN_HOME/tool-policy.log"); then
    REASON=$(cat "$RUN_HOME/tool-policy.log")
    printf '%s\n' "$REASON" >&2
    job_log "::error title=Unsupported tool rule::$REASON"
    exit 1
  fi
  while IFS= read -r NOTE; do
    [ -z "$NOTE" ] || job_log "::notice title=Tool rule left out::$NOTE"
  done < "$RUN_HOME/tool-policy.log"
  [ -z "$TOOL_POLICY" ] || printf '\n%s\n' "$TOOL_POLICY" >> "$RUN_HOME/config.toml"
  # Vibe matches a Bash rule as a command prefix: the pre_tool hook matches it as Claude Code
  # does, and strict turns a failure of the hook into a refusal of the call.
  if [ -f "$VIBE_BASH_RULES_FILE" ]; then
    case "$HARNESS_DIR$RUN_HOME" in
      *\'*|*\"*|*\\*)
        job_log "::error::the harness path '$HARNESS_DIR' or '$RUN_HOME' holds a quote or a backslash, which hooks.toml cannot hold"
        exit 1 ;;
    esac
    {
      echo '[[hooks]]'
      echo 'name = "claude-code-bash-rules"'
      echo 'type = "pre_tool"'
      echo 'match = "re:bash|process_start"'
      echo 'strict = true'
      echo 'timeout = 30.0'
      echo "command = \"python3 -I '$HARNESS_DIR/bash-guard.py' '$VIBE_BASH_RULES_FILE'\""
    } > "$RUN_HOME/hooks.toml"
  fi
fi
export VIBE_HOME="$RUN_HOME"

# --add-dir: a headless run refuses a path outside its working directories. log_dir holds the
# context of a duty and its result files; /tmp a Cypress log; ~/.cache the Cypress binary; the
# workspace the checkout above cortex, which the agent names by its absolute path.
ARGS=(--prompt-file "$PROMPT_FILE" --output streaming --output-dir "$LOG_DIR" --trust --add-dir "$LOG_DIR"
  --add-dir /tmp --add-dir "$HOME/.cache")
[ -n "${GITHUB_WORKSPACE:-}" ] && ARGS+=(--add-dir "$GITHUB_WORKSPACE")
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

# The cortex session of the run. cortex implements the claude-code harness alone, and its tools
# that hold a worktree, such as cortex-sources acquire and jahia-pr, need a session id and a
# harness. These are the variables that cortex's .claude/settings.json gives a Claude Code
# session, and the session directory its SessionStart hook creates. exec keeps the PID.
# Temporary: remove once cortex implements the vibe harness (multi-harness support in cortex).
export CORTEX_HARNESS=claude-code
export CORTEX_SESSION_VARIABLE=CORTEX_VIBE_SESSION_ID
export CORTEX_VIBE_SESSION_ID="vibe-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}-$$"
export CORTEX_PROCESS_VARIABLE=CORTEX_VIBE_PID
export CORTEX_VIBE_PID=$$
mkdir -p "local/sessions/$CORTEX_VIBE_SESSION_ID"
exec vibe "${ARGS[@]}"

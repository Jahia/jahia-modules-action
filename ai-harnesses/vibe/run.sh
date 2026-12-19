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
# leak one run's model or tool lists into the next.
RUN_HOME=$(mktemp -d "$RUNNER_TEMP/vibe-home-run.XXXXXX")
cp -R "$VIBE_HOME_TEMPLATE/." "$RUN_HOME/"
# The fragment on stdin lands before the first table of config.toml: it opens on top-level keys
# such as disabled_tools, which appended would join the template's last [[models]] table.
insert_policy() {
  local config="$RUN_HOME/config.toml" line
  line=$(grep -n -m1 '^\[' "$config" | cut -d: -f1) || true
  if [ -z "$line" ]; then
    cat >> "$config"
    return
  fi
  { head -n "$((line - 1))" "$config"; cat; echo; tail -n "+$line" "$config"; } > "$config.new"
  mv "$config.new" "$config"
}
# The tool policy: the vibe_tool_permissions fragment alone when given, since both it and the
# translation would declare the same tables twice; else the translation of the Claude Code rules.
if [ -n "${INPUT_VIBE_TOOL_PERMISSIONS:-}" ]; then
  if [ -n "${INPUT_CLAUDE_CODE_ALLOWED_TOOLS:-}" ] || [ -n "${INPUT_CLAUDE_CODE_DISALLOWED_TOOLS:-}" ]; then
    job_log "::notice title=Claude Code tool rules left out::vibe_tool_permissions is set and is the whole tool policy of the run, so the claude_code_allowed_tools and claude_code_disallowed_tools rules are ignored"
  fi
  printf '%s\n' "$INPUT_VIBE_TOOL_PERMISSIONS" | insert_policy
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
  [ -z "$TOOL_POLICY" ] || printf '%s\n' "$TOOL_POLICY" | insert_policy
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
COMMON=(--output streaming --output-dir "$LOG_DIR" --trust --add-dir "$LOG_DIR"
  --add-dir /tmp --add-dir "$HOME/.cache")
[ -n "${GITHUB_WORKSPACE:-}" ] && COMMON+=(--add-dir "$GITHUB_WORKSPACE")
# ai-agent-run stops the session at BUDGET_MINUTES; --time-limit asks Vibe to close it itself a
# minute earlier, so the end is orderly whenever Vibe honours it. A resume gets what remains.
END_AT=
if [ -n "${BUDGET_MINUTES:-}" ]; then
  LIMIT=$((BUDGET_MINUTES * 60 - 60))
  if [ "$LIMIT" -lt 30 ]; then LIMIT=30; fi
  END_AT=$(( $(date +%s) + LIMIT ))
fi
time_limit() { [ -z "$END_AT" ] || echo "--time-limit $(( END_AT - $(date +%s) ))"; }
# A known session id, so a resume names the session; no id, no resume.
SESSION_ID=$(cat /proc/sys/kernel/random/uuid 2>/dev/null || python3 -I -c 'import uuid; print(uuid.uuid4())' 2>/dev/null || true)
FIRST=(--prompt-file "$PROMPT_FILE")
[ -n "$SESSION_ID" ] && FIRST+=(--session-id "$SESSION_ID")
# --model rather than active_model: scoped to this invocation; the template's active model, the
# one of the job's complexity tier, answers when the caller names none. Vibe refuses it on a resume.
[ -n "${AGENT_MODEL:-}" ] && FIRST+=(--model "$AGENT_MODEL")

# The cortex session of the run. cortex implements the claude-code harness alone, and its tools
# that hold a worktree, such as cortex-sources acquire and jahia-pr, need a session id and a
# harness. These are the variables that cortex's .claude/settings.json gives a Claude Code
# session, and the session directory its SessionStart hook creates. The PID is this script's,
# which lives across the resumes.
# Temporary: remove once cortex implements the vibe harness (multi-harness support in cortex).
export CORTEX_HARNESS=claude-code
export CORTEX_SESSION_VARIABLE=CORTEX_VIBE_SESSION_ID
export CORTEX_VIBE_SESSION_ID="vibe-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}-$$"
export CORTEX_PROCESS_VARIABLE=CORTEX_VIBE_PID
export CORTEX_VIBE_PID=$$
mkdir -p "local/sessions/$CORTEX_VIBE_SESSION_ID"

# The budget signal of the action reaches this script: pass it on to the CLI, and resume no more.
VIBE_PID=
STOPPED=
# shellcheck disable=SC2329 # the trap calls it.
stop_vibe() { STOPPED=1; [ -z "$VIBE_PID" ] || kill -TERM "$VIBE_PID" 2>/dev/null || true; }
trap stop_vibe TERM INT
run_vibe() {
  local rc=0
  vibe "$@" &
  VIBE_PID=$!
  wait "$VIBE_PID" || rc=$?
  # A trapped signal interrupts wait: wait again for the exit code of the CLI itself.
  while [ -n "$STOPPED" ] && kill -0 "$VIBE_PID" 2>/dev/null; do
    rc=0
    wait "$VIBE_PID" || rc=$?
  done
  VIBE_PID=
  return "$rc"
}

# The session journal keeps what a background process printed as raw segments: write a readable
# copy of each to processes/<process id>.log.
copy_process_output() {
  local dir
  for dir in "$LOG_DIR"/session/processes/*/; do
    [ -d "${dir}segments" ] || continue
    mkdir -p "$LOG_DIR/processes"
    cat "${dir}"segments/* 2>/dev/null | tr -d '\r' \
      | sed -E "s/$(printf '\033')\\[[0-9;?]*[A-Za-z]//g" > "$LOG_DIR/processes/$(basename "$dir").log" || true
  done
}

# A headless Vibe session ends at the first reply with no tool call, even with work left. With
# AGENT_CONTINUE_CHECK, a command whose exit 0 says the work remains, a session that ended cleanly
# is resumed while time remains, at most MAX_CONTINUES times.
MAX_CONTINUES=3
MIN_SECONDS_TO_CONTINUE=120
CONTINUE_PROMPT="$RUN_HOME/continue.prompt.md"
cat > "$CONTINUE_PROMPT" <<'EOF'
Your last reply called no tool, so the session stopped, but the work is not finished. Continue
from where you stopped. While work remains, every reply calls a tool: a reply with text alone
ends the session. When the work is done, or cannot go further, finish it as your instructions
say before your last reply.
EOF

RC=0
# shellcheck disable=SC2046 # time_limit prints a flag and its value, or nothing.
run_vibe "${FIRST[@]}" "${COMMON[@]}" $(time_limit) || RC=$?
CONTINUES=0
while [ "$RC" -eq 0 ] && [ -z "$STOPPED" ] && [ -n "${AGENT_CONTINUE_CHECK:-}" ] && [ -n "$SESSION_ID" ] \
  && [ "$CONTINUES" -lt "$MAX_CONTINUES" ]; do
  if [ -n "$END_AT" ] && [ $(( END_AT - $(date +%s) )) -lt "$MIN_SECONDS_TO_CONTINUE" ]; then
    job_log "::notice title=Session not resumed::less than ${MIN_SECONDS_TO_CONTINUE}s of the budget remain"
    break
  fi
  CHECK=0
  bash -c "$AGENT_CONTINUE_CHECK" >&2 || CHECK=$?
  [ "$CHECK" -eq 0 ] || break
  CONTINUES=$((CONTINUES + 1))
  job_log "::notice title=Session resumed::the session ended before its work was done — resume $CONTINUES of $MAX_CONTINUES"
  # Each run of the CLI rewrites export.json: keep the one of the run that ended.
  [ ! -f "$LOG_DIR/export.json" ] || mv "$LOG_DIR/export.json" "$LOG_DIR/export.$CONTINUES.json"
  # shellcheck disable=SC2046
  run_vibe --resume "$SESSION_ID" --prompt-file "$CONTINUE_PROMPT" "${COMMON[@]}" $(time_limit) || RC=$?
done
copy_process_output
exit "$RC"

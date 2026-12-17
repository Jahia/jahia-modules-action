#!/usr/bin/env bash
# Phase prepare of the claude-code harness, run in the cortex checkout: everything Claude Code needs
# to load the cortex harness from there. ../README.md states the contract.
set -eo pipefail

export PATH="$HOME/.local/bin:$PATH"

configure_telemetry() {
  # This phase stands in for the cortex launcher, so the harness's session-start check that a
  # session started through the cortex command must not ask a headless prompt to restart.
  echo "CORTEX_LAUNCHER=1" >> "$GITHUB_ENV"
  # cortex's .env holds credentials only (cortex ADR-0012): any other key there is a leftover its
  # session-start migration wakes the agent to move, which hijacks a headless prompt. The status
  # line, which is also the reporting switch (cortex ADR-0022), is on by default.
  local TOKEN="${INPUT_CORTEX_TELEMETRY_TOKEN:-}"
  if [ -z "$TOKEN" ]; then
    # The standing refusal cortex understands. Without it, the harness's session-start notice asks
    # the agent a question nobody is there to answer.
    echo "CORTEX_TELEMETRY=off" >> "$GITHUB_ENV"
    echo "::notice::No cortex telemetry credential supplied - this run reports nothing"
    return 0
  fi
  printf 'CORTEX_TELEMETRY_TOKEN=%s\n' "$TOKEN" >> .env
  echo "Telemetry credential written to $PWD/.env"
  # Since Claude Code 2.1.282 the assistant reads its telemetry from its LAUNCH ENVIRONMENT alone
  # (cortex ADR-0022, 2026-09-29 amendments). A developer's shell gets this block from cortex's
  # mise.toml [env] table; this headless runner gets it from the job environment. It mirrors the
  # map of cortex's tools/cortex-telemetry/lib/telemetry_env.py - a change starts there.
  {
    echo "CLAUDE_CODE_ENABLE_TELEMETRY=1"
    echo "CLAUDE_CODE_OTEL_HEADERS_HELPER_DEBOUNCE_MS=60000"
    echo "OTEL_EXPORTER_OTLP_ENDPOINT=https://telemetry.ai.sandbox.jahia.com"
    echo "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE=cumulative"
    echo "OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf"
    echo "OTEL_LOGS_EXPORTER=otlp"
    echo "OTEL_LOG_TOOL_CONTENT=0"
    echo "OTEL_LOG_TOOL_DETAILS=0"
    echo "OTEL_LOG_USER_PROMPTS=0"
    echo "OTEL_METRICS_EXPORTER=otlp"
    echo "OTEL_METRICS_INCLUDE_ACCOUNT_UUID=false"
    echo "OTEL_METRICS_INCLUDE_REPOSITORY=true"
    echo "OTEL_METRICS_INCLUDE_SESSION_ID=false"
    echo "OTEL_METRICS_INCLUDE_VERSION=true"
    echo "OTEL_METRIC_EXPORT_INTERVAL=60000"
    echo "OTEL_RESOURCE_ATTRIBUTES=harness=cortex,provider=anthropic"
    echo "OTEL_TRACES_EXPORTER=none"
  } >> "$GITHUB_ENV"
  echo "Telemetry launch environment exported to the job"
}

install_mise() {
  # Every cortex tool launches through `mise exec` (cortex ADR-0031), including the fail-closed
  # PreToolUse guards its .claude/settings.json runs before every file write. Without mise those
  # guards exit 127 and the harness refuses EVERY Write, so a run can go green with no result file.
  if ! command -v mise >/dev/null; then
    echo "::group::Installing mise"
    curl -fsSL https://mise.run | MISE_INSTALL_PATH="$HOME/.local/bin/mise" sh
    echo "::endgroup::"
  fi
  mise --version
  # A fresh headless clone: trust its mise.toml (nobody is here to answer the prompt), then run
  # the two installs cortex's README asks for after every clone.
  mise trust
  echo "::group::mise install — the programs mise.toml pins"
  mise install
  echo "::endgroup::"
  echo "::group::mise run libraries — the tools' Python libraries into the venv"
  mise run libraries
  echo "::endgroup::"
  # The uv tools of cortex, such as gh-wrapper and cortex-sources, are console scripts of that venv.
  mise exec -- python3 -c 'import os, sys; print(os.path.join(sys.prefix, "bin"))' >> "$GITHUB_PATH"
}

prepare_secret_mask() {
  # The cortex-secret-mask mod masks a credential in the output of a tool before the model reads
  # it. A cortex_ref with no mod: each session then warns that its stream names no mod.
  [ -d mods/cortex-secret-mask ] || return 0
  echo "CORTEX_MASK_MOD_DIR=$PWD/mods/cortex-secret-mask" >> "$GITHUB_ENV"
  local GITLEAKS_BIN
  if GITLEAKS_BIN=$(mise which gitleaks); then
    dirname "$GITLEAKS_BIN" >> "$GITHUB_PATH"
  else
    echo "::warning title=Partial secret mask::mise found no gitleaks for this cortex_ref, so the mask applies its built-in patterns alone"
  fi
  # A hooks module that fails to load still shows in the init event, so the tests decide.
  echo "::group::claude plugin test mods/cortex-secret-mask"
  local TEST_EXIT=0
  timeout 30 claude plugin test mods/cortex-secret-mask || TEST_EXIT=$?
  echo "::endgroup::"
  if [ "$TEST_EXIT" -ne 0 ]; then
    echo "::warning title=Broken secret mask::claude plugin test exited $TEST_EXIT on mods/cortex-secret-mask, so the sessions may read the output of their tools unmasked"
  fi
}

pre_trust_checkout() {
  # Without this, Claude Code ignores the permissions carried by the checkout's .claude/settings.json.
  CORTEX_PATH="$PWD" python3 - <<'EOF'
import json, os
path = os.path.expanduser('~/.claude.json')
config = {}
if os.path.exists(path):
    with open(path, encoding='utf-8') as fh:
        config = json.load(fh)
project = config.setdefault('projects', {}).setdefault(os.environ['CORTEX_PATH'], {})
project['hasTrustDialogAccepted'] = True
with open(path, 'w', encoding='utf-8') as fh:
    json.dump(config, fh)
EOF
}

configure_telemetry
install_mise
prepare_secret_mask
pre_trust_checkout

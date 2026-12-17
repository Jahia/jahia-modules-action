#!/usr/bin/env bash
# Phase install of the vibe harness: the CLI, its provider and the VIBE_HOME template.
# ../README.md states the contract.
set -eo pipefail

# The model names land inside quoted TOML strings: refuse anything that could not be a model name
# before it can break the file. Spaces around the commas are dropped.
# VIBE_ALLOWED_MODELS comes from ai-agent-setup's Resolve step: the unique models of the tier
# table, as the JSON list Vibe reads from that variable too; AGENT_MODEL is the tier of this job,
# when the caller named one. A comma-separated list is still read.
VIBE_MODELS="${VIBE_ALLOWED_MODELS:-}"
case "$VIBE_MODELS" in
  \[*)
    if ! VIBE_MODELS=$(python3 -c 'import json, sys; print(",".join(json.loads(sys.argv[1])))' "$VIBE_MODELS" 2>/dev/null); then
      echo "::error::VIBE_ALLOWED_MODELS is no JSON list of model names: $VIBE_ALLOWED_MODELS"
      exit 1
    fi ;;
esac
MODELS_COMPACT=${VIBE_MODELS// /}
case "$MODELS_COMPACT" in
  "")
    echo "::error title=No Vibe models::harness 'vibe' runs on a named model: give ai-agent-setup a models_config whose 'vibe' section names the tiers (the AI_AGENT_MODELS organization variable in the reusable workflows)"
    exit 1 ;;
  *[!A-Za-z0-9.,_:/-]*)
    echo "::error::the vibe model list '$VIBE_MODELS' holds a character no model name uses"
    exit 1 ;;
esac
IFS=',' read -r -a SPLIT <<< "$MODELS_COMPACT"
MODELS=()
for M in "${SPLIT[@]}"; do
  if [ -n "$M" ]; then MODELS+=("$M"); fi
done
if [ "${#MODELS[@]}" -eq 0 ]; then
  echo "::error::the vibe model list '$VIBE_MODELS' names no model"
  exit 1
fi
# The model of the job's complexity tier, when the tier resolves to one; else the first of the list.
ACTIVE_MODEL="${AGENT_MODEL:-${MODELS[0]}}"

# mistral-vibe is a Python package, installed as a uv tool: an environment of its own, with a
# Python uv fetches when the runner's is too old, and no python3-venv, which runner images lack.
WANTED_VERSION="${INPUT_VIBE_VERSION:-latest}"
case "$WANTED_VERSION" in
  latest) SPEC="mistral-vibe" ;;
  *) SPEC="mistral-vibe==${WANTED_VERSION}" ;;
esac
mkdir -p "$HOME/.local/bin"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  echo "::group::Installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh
  echo "::endgroup::"
fi
echo "::group::Installing $SPEC"
UV_TOOL_BIN_DIR="$HOME/.local/bin" uv tool install --force --python 3.12 "$SPEC"
echo "::endgroup::"
echo "$HOME/.local/bin" >> "$GITHUB_PATH"

MISTRAL_KEY="${INPUT_VIBE_MISTRAL_API_KEY:-}"
if [ -n "$MISTRAL_KEY" ]; then
  case "$MISTRAL_KEY" in
    *$'\n'*|*$'\r'*)
      echo "::error::vibe_mistral_api_key holds a line break, so it cannot be a key"
      exit 1 ;;
  esac
  echo "::add-mask::$MISTRAL_KEY"
  echo "MISTRAL_API_KEY=$MISTRAL_KEY" >> "$GITHUB_ENV"
  MISTRAL_BASE="${INPUT_VIBE_MISTRAL_BASE_URL:-https://api.mistral.ai}"
  case "$MISTRAL_BASE" in
    https://*) ;;
    *) echo "::error::vibe_mistral_base_url '$MISTRAL_BASE' is no https URL"; exit 1 ;;
  esac
  PROVIDER_NAME="mistral"
  API_BASE="${MISTRAL_BASE%/}/v1"
  KEY_VAR="MISTRAL_API_KEY"
  BACKEND="mistral"
  USES_GATEWAY=false
  echo "::notice title=Vibe credentials::Vibe talks to the Mistral API at $MISTRAL_BASE with vibe_mistral_api_key. The LiteLLM gateway is not used."
else
  if [ -z "${INPUT_ANTHROPIC_BASE_URL:-}" ] || [ -z "${INPUT_ANTHROPIC_AUTH_TOKEN:-}" ]; then
    echo "::error::No Vibe credentials: set vibe_mistral_api_key, or both anthropic_base_url and anthropic_auth_token"
    exit 1
  fi
  echo "::warning title=Vibe credentials::vibe_mistral_api_key is empty (the AI_MISTRAL_AUTH_TOKEN secret in the reusable workflows), so Vibe talks to the LiteLLM gateway."
  echo "VIBE_API_KEY=$INPUT_ANTHROPIC_AUTH_TOKEN" >> "$GITHUB_ENV"
  PROVIDER_NAME="jahia-litellm"
  # The same gateway serves an OpenAI-compatible route under /v1.
  API_BASE="${INPUT_ANTHROPIC_BASE_URL%/}/v1"
  KEY_VAR="VIBE_API_KEY"
  BACKEND="generic"
  USES_GATEWAY=true
fi

# Vibe reads its provider from the config.toml of its VIBE_HOME and writes its state back into
# it, so this is a template that run.sh and smoke.sh copy to a fresh home each time.
TEMPLATE_DIR="$RUNNER_TEMP/vibe-home-template"
mkdir -p "$TEMPLATE_DIR"
{
  echo '# Written by the vibe harness of jahia-modules-action. A run copies this directory to a'
  echo '# fresh VIBE_HOME, because Vibe writes its state back into config.toml.'
  echo "active_model = \"$ACTIVE_MODEL\""
  echo 'allowed_models = ['
  for M in "${MODELS[@]}"; do echo "    \"$M\","; done
  echo ']'
  echo 'default_approval_policy = "ask"'
  echo 'enable_telemetry = false'
  echo 'enable_otel = false'
  echo 'enable_update_checks = false'
  echo 'enable_auto_update = false'
  echo 'enable_connectors = false'
  echo 'enable_mcp = false'
  echo 'enable_pr_monitoring = false'
  echo 'enable_notifications = false'
  echo 'bypass_tool_permissions = false'
  echo 'enable_auto_approve = false'
  echo ''
  echo '[[providers]]'
  echo "name = \"$PROVIDER_NAME\""
  echo "api_base = \"$API_BASE\""
  echo "api_key_env_var = \"$KEY_VAR\""
  echo "backend = \"$BACKEND\""
  echo 'api_style = "openai"'
  for M in "${MODELS[@]}"; do
    echo ''
    echo '[[models]]'
    echo "name = \"$M\""
    echo "provider = \"$PROVIDER_NAME\""
    echo "alias = \"$M\""
    echo "display_name = \"$M ($PROVIDER_NAME)\""
  done
} > "$TEMPLATE_DIR/config.toml"
echo "VIBE_HOME template written to $TEMPLATE_DIR/config.toml (provider: $PROVIDER_NAME, models: ${MODELS[*]})"

{
  echo "VIBE_HOME_TEMPLATE=$TEMPLATE_DIR"
  echo "AGENT_USES_GATEWAY=$USES_GATEWAY"
  echo "AGENT_CLI_VERSION=$("$HOME/.local/bin/vibe" --version)"
} >> "$GITHUB_ENV"

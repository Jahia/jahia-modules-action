#!/usr/bin/env bash
# Phase install of the claude-code harness: the CLI, then its credentials. ../README.md states the contract.
set -eo pipefail

export PATH="$HOME/.local/bin:$PATH"
WANTED_VERSION="${INPUT_CLAUDE_CODE_VERSION:-stable}"

install_cli() {
  if [ "${INPUT_REUSE_INSTALLED_CLAUDE_CODE:-false}" = "true" ] && command -v claude >/dev/null; then
    # `claude --version` prints "<version> (Claude Code)".
    HAVE_VERSION=$(claude --version 2>/dev/null | awk '{print $1}') || HAVE_VERSION=""
    REUSE=false
    if [ -n "$HAVE_VERSION" ]; then
      case "$WANTED_VERSION" in
        stable|latest) REUSE=true ;;
        *) [ "$HAVE_VERSION" = "$WANTED_VERSION" ] && REUSE=true ;;
      esac
    fi
    if [ "$REUSE" = "true" ]; then
      echo "Claude Code CLI $HAVE_VERSION already installed, reused (wanted: $WANTED_VERSION)"
      return 0
    fi
    echo "Installed Claude Code CLI (${HAVE_VERSION:-unreadable}) is not the wanted $WANTED_VERSION: installing it"
  fi
  echo "Installing Claude Code CLI ($WANTED_VERSION)"
  curl -fsSL https://claude.ai/install.sh | bash -s -- "$WANTED_VERSION"
}

configure_credentials() {
  {
    echo "DISABLE_AUTOUPDATER=1"
    # A CI job runs on an ephemeral runner, so nothing an agent writes to its auto memory is read
    # again. Left on, the agent spends turns, and wall clock, on notes the next runner never sees.
    echo "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1"
  } >> "$GITHUB_ENV"
  local OAUTH_TOKEN="${INPUT_CLAUDE_CODE_OAUTH_TOKEN:-}"
  if [ -n "$OAUTH_TOKEN" ]; then
    # The opt-in path: a subscription OAuth token talks to Anthropic directly. ANTHROPIC_AUTH_TOKEN
    # and ANTHROPIC_API_KEY both outrank CLAUDE_CODE_OAUTH_TOKEN, and the documentation does not say
    # that an empty value counts as unset, so the gateway variables are left out altogether.
    case "$OAUTH_TOKEN" in
      *$'\n'*|*$'\r'*)
        echo "::error::claude_code_oauth_token holds a line break, so it cannot be a token"
        exit 1 ;;
    esac
    echo "::add-mask::$OAUTH_TOKEN"
    echo "CLAUDE_CODE_OAUTH_TOKEN=$OAUTH_TOKEN" >> "$GITHUB_ENV"
    if [ -n "${ANTHROPIC_API_KEY:-}" ] || [ -n "${ANTHROPIC_AUTH_TOKEN:-}" ]; then
      echo "::warning title=Competing credential::ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN is set in this job and outranks the OAuth token, so Claude Code will not use the token"
    fi
    echo "::notice title=Claude Code credentials::Claude Code uses the CLAUDE_CODE_OAUTH_TOKEN of this repository and talks to Anthropic directly. The LiteLLM gateway is not used."
    echo "AGENT_USES_GATEWAY=false" >> "$GITHUB_ENV"
    return 0
  fi
  if [ -z "${INPUT_ANTHROPIC_BASE_URL:-}" ] || [ -z "${INPUT_ANTHROPIC_AUTH_TOKEN:-}" ]; then
    echo "::error::No Claude Code credentials: set claude_code_oauth_token, or both anthropic_base_url and anthropic_auth_token"
    exit 1
  fi
  {
    echo "ANTHROPIC_BASE_URL=$INPUT_ANTHROPIC_BASE_URL"
    echo "ANTHROPIC_AUTH_TOKEN=$INPUT_ANTHROPIC_AUTH_TOKEN"
    # The tier models of the resolved policy (ALIAS_*), when there was one: the CLI's internal
    # routing (helper calls on haiku, hard reasoning on opus) follows the org policy too.
    [ -n "${ALIAS_OPUS_MODEL:-}" ] && echo "ANTHROPIC_DEFAULT_OPUS_MODEL=$ALIAS_OPUS_MODEL"
    [ -n "${ALIAS_SONNET_MODEL:-}" ] && echo "ANTHROPIC_DEFAULT_SONNET_MODEL=$ALIAS_SONNET_MODEL"
    [ -n "${ALIAS_HAIKU_MODEL:-}" ] && echo "ANTHROPIC_DEFAULT_HAIKU_MODEL=$ALIAS_HAIKU_MODEL"
    echo "AGENT_USES_GATEWAY=true"
  } >> "$GITHUB_ENV"
}

install_cli
echo "$HOME/.local/bin" >> "$GITHUB_PATH"
configure_credentials
echo "AGENT_CLI_VERSION=$(claude --version)" >> "$GITHUB_ENV"

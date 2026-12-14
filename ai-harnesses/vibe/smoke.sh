#!/usr/bin/env bash
# Phase smoke of the vibe harness: one real round trip (CLI -> provider -> model), so auth, the
# provider block and the network path fail here, not mid-agent-run. ../README.md states the contract.
set -eo pipefail

export PATH="$HOME/.local/bin:$PATH"
# The fixed folder a calling job uploads as the ai-agent-setup-logs artifact when the setup fails.
LOG_DIR="$RUNNER_TEMP/ai-agent-setup-logs"
mkdir -p "$LOG_DIR"
SMOKE_DIR=$(mktemp -d "$RUNNER_TEMP/vibe-smoke.XXXXXX")
# A throwaway copy of the template: Vibe writes its state back into the config.toml it runs with.
cp -R "$VIBE_HOME_TEMPLATE" "$SMOKE_DIR/home"
printf 'Reply with exactly one word: ok\n' > "$SMOKE_DIR/prompt.txt"
OUTPUT=$(cd "$SMOKE_DIR" && VIBE_HOME="$SMOKE_DIR/home" timeout 300 \
  vibe --prompt-file "$SMOKE_DIR/prompt.txt" --output streaming --output-dir "$SMOKE_DIR/out" --trust \
  2> "$LOG_DIR/smoke.stderr.log") || {
  echo "::error::Vibe smoke test failed — the agent cannot reach the model through its provider"
  tail -5 "$LOG_DIR/smoke.stderr.log" || true
  exit 1
}
printf '%s\n' "$OUTPUT" > "$LOG_DIR/smoke.stream.jsonl"
if [ -z "$OUTPUT" ]; then
  echo "::error::Vibe smoke test produced no output — last stderr lines follow"
  tail -5 "$LOG_DIR/smoke.stderr.log" || true
  exit 1
fi
echo "Hello-world OK — $(printf '%s\n' "$OUTPUT" | wc -l | tr -d ' ') stream events"

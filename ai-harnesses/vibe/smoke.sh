#!/usr/bin/env bash
# Phase smoke of the vibe harness, run in the cortex checkout: one real round trip (CLI -> provider
# -> model), so auth, the provider block and the network path fail here, not mid-agent-run, then
# the cortex-selftest token, so a session that sees none of the cortex skills fails here too.
# ../README.md states the contract.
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

# The hello world proves the gateway; this proves the cortex harness: with the skill_paths that
# prepare.sh wrote into the template, the agent must return the fixed token of the cortex-selftest
# skill, a string that lives nowhere else. It is asked for by the skill's exact name and checked
# against a literal, so the result does not depend on the model picking a skill from a fuzzy
# description. The token is a contract with Jahia/cortex; see its ADR-0017.
CHECK_DIR=$(mktemp -d "$RUNNER_TEMP/vibe-cortex-check.XXXXXX")
cp -R "$VIBE_HOME_TEMPLATE" "$CHECK_DIR/home"
printf 'Run the Cortex self-test: use the cortex-selftest skill and reply with ONLY the token it gives you — no other text.\n' > "$CHECK_DIR/prompt.txt"
ANSWER=$(VIBE_HOME="$CHECK_DIR/home" timeout 300 \
  vibe --prompt-file "$CHECK_DIR/prompt.txt" --output text --output-dir "$CHECK_DIR/out" --trust \
  2> "$LOG_DIR/cortex-check.stderr.log") || {
  echo "::error::Cortex harness check failed to run — last stderr lines follow"
  tail -5 "$LOG_DIR/cortex-check.stderr.log" || true
  exit 1
}
printf '%s\n' "$ANSWER" > "$LOG_DIR/cortex-check.answer.txt"
case "$ANSWER" in
  *CORTEX-SELFTEST-OK-7fK2aQ9x*) echo "Cortex harness OK — cortex-selftest token returned. Answer: $(printf '%s' "$ANSWER" | head -c 200)" ;;
  *)
    echo "::error::The agent does not see the cortex harness (expected the cortex-selftest token). Answer: $(printf '%s' "$ANSWER" | head -c 200)"
    exit 1 ;;
esac

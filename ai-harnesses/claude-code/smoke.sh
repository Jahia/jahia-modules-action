#!/usr/bin/env bash
# Phase smoke of the claude-code harness, run in the cortex checkout. ../README.md states the contract.
set -eo pipefail

export PATH="$HOME/.local/bin:$PATH"
CHECKOUT="$PWD"
# A fixed path: the calling job uploads it as the ai-agent-setup-logs artifact when the setup
# fails, and ai-agent-failure-note reads the HTTP status of the gateway from it.
LOG_DIR="$RUNNER_TEMP/ai-agent-setup-logs"
mkdir -p "$LOG_DIR"

# Judges the JSON result of one check: the result names the HTTP status of the gateway and its
# message, which the exit code and the stderr of the CLI do not (a rate limit reads there as an
# unrecognized model). Usage: judge <name> <exit-code> [<expected-token>]
judge() {
  EXIT_CODE="$2" EXPECTED="${3:-}" CHECK="$1" python3 - "$LOG_DIR/$1.result.json" "$LOG_DIR/$1.stderr.log" <<'EOF'
import json, os, sys
result_path, stderr_path = sys.argv[1], sys.argv[2]
exit_code = int(os.environ['EXIT_CODE'])
expected = os.environ['EXPECTED']
label = 'smoke test' if os.environ['CHECK'] == 'smoke' else 'cortex harness check'
try:
    with open(result_path, encoding='utf-8') as fh:
        result = json.load(fh)
except (OSError, ValueError):
    result = {}
answer = str(result.get('result') or '')
message = ' '.join(answer.split())[:400]
status = result.get('api_error_status')
if status:
    print(f'::error title=Model gateway answered HTTP {status}::the {label} was refused by the gateway: {message}')
    sys.exit(1)
if exit_code != 0 or not result or (not expected and result.get('is_error')):
    if expected:
        print(f'::error::Cortex harness check failed to run (exit code {exit_code})')
    else:
        print(f'::error::Claude Code smoke test failed (exit code {exit_code}): the agent cannot reach the model through the gateway. {message}')
    try:
        with open(stderr_path, encoding='utf-8') as fh:
            print(''.join(fh.readlines()[-5:]))
    except OSError:
        pass
    sys.exit(1)
if expected:
    if result.get('is_error') or expected not in answer:
        print('::error::The agent does not see the cortex harness (expected the cortex-selftest token). Answer: ' + answer[:200])
        sys.exit(1)
    print('Cortex harness OK — cortex-selftest token returned. Answer: ' + answer[:200])
else:
    models = ', '.join(result.get('modelUsage', {}).keys()) or 'unknown'
    print(f"Hello-world OK — model(s): {models}, duration: {result.get('duration_ms')}ms, response: {answer[:80]!r}")
EOF
}

# A real round trip (CLI -> gateway -> model): auth, model aliases and the network path are all
# exercised, so a broken setup fails here, not mid-agent-run. It runs outside the checkout, so the
# cortex harness does not load and the check stays about the gateway.
set +e
(cd "${GITHUB_WORKSPACE:-$HOME}" && claude -p "Reply with exactly one word: ok" --permission-mode dontAsk --output-format json) \
  > "$LOG_DIR/smoke.result.json" 2> "$LOG_DIR/smoke.stderr.log"
EXIT_CODE=$?
set -e
judge smoke "$EXIT_CODE"

# The hello world proves the gateway; this proves the cortex harness: started from the checkout,
# the agent must return the fixed token of the cortex-selftest skill, a string that lives nowhere
# else. It is asked for by the skill's exact name and checked against a literal, so the result does
# not depend on the model picking a skill from a fuzzy description. The token is a contract with
# Jahia/cortex; see its ADR-0017.
set +e
(cd "$CHECKOUT" && claude -p "Run the Cortex self-test: use the cortex-selftest skill and reply with ONLY the token it gives you — no other text." --permission-mode dontAsk --output-format json) \
  > "$LOG_DIR/cortex-check.result.json" 2> "$LOG_DIR/cortex-check.stderr.log"
EXIT_CODE=$?
set -e
judge cortex-check "$EXIT_CODE" 'CORTEX-SELFTEST-OK-7fK2aQ9x'

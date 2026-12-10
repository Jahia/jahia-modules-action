# ai-agent-run

Runs **one agent** — a Claude Code session from the [cortex](https://github.com/Jahia/cortex)
harness, or a Mistral Vibe session — the way every scheduled AI duty of Jahia runs it, so a new
duty no longer inlines the whole CLI invocation as a raw shell step. The calling workflow stays
the duty: it writes the prompt, names the tool surface and passes the credentials; this action
only runs the agent and keeps the logs. The `harness` input picks the CLI, and the
[`ai-agent-setup` README](../ai-agent-setup/README.md#choosing-the-harness) states how a
workflow resolves it from the `AI_AGENT_HARNESS` organization variable.

Duties with a dedicated action — [`ai-pr-review`](../ai-pr-review),
[`ai-incident-triage`](../ai-incident-triage), [`ai-bug-scoring`](../ai-bug-scoring),
`ai-issue-agent` — keep using their own action: each carries duty-specific steps (prompt
building, posting, verification) this generic runner deliberately does not.

## Requirements

- [`ai-agent-setup`](../ai-agent-setup) ran earlier in the job: it installs the CLI, exports
  the gateway environment and `CORTEX_MASK_MOD_DIR`, and clones the cortex checkout whose path
  this action takes as `cortex_path`. Pair it with [`mtls-tunnel`](../mtls-tunnel) when the
  gateway sits behind the tunnel.
- A GNU userland (`timeout`): the budget enforcement assumes an Ubuntu runner.

## What it does

1. Validates that exactly one of `prompt` and `prompt_file` is set, creates `log_dir` and
   stores the prompt there as `agent.prompt.md`. The prompt travels through step `env` and that
   file — never through a template expression in a script body, where its content would execute
   as shell.
2. Runs, from `cortex_path` so the harness auto-loads:

   ```
   claude -p "$(cat "$LOG_DIR/agent.prompt.md")" \
     --allowedTools … [--disallowedTools …] --add-dir "$LOG_DIR" \
     --permission-mode … --output-format stream-json --verbose \
     [--debug-file …] [--model …] [--plugin-dir "$CORTEX_MASK_MOD_DIR"]
   ```

   The stream lands in `log_dir/agent.stream.jsonl`, stderr in `log_dir/agent.stderr.log`.
   While it runs, one line per stream event goes to the job log — the text the agent says and
   each tool it reaches for — so a watcher sees the agent moving. Tool results are never
   printed. `progress: false` keeps the step quiet, and a runner without `jq` just loses the
   lines, never the run.
3. Warns when the stream's init event names no `cortex-secret-mask` mod: the session then ran
   with no secret mask, or died before its init event.
4. Propagates the agent's exit code, with the last stderr lines on failure.

With `harness: vibe` the run step changes shape, because the two CLIs share no flag:

```
vibe --prompt-file "$LOG_DIR/agent.prompt.md" --output streaming \
  --output-dir "$LOG_DIR" --trust [--time-limit …] [--model …]
```

Vibe takes no tool rule on the command line: `allowed_tools` and `disallowed_tools` are ignored
(with a notice), and the tool policy of the run is the `vibe_tool_permissions` TOML fragment,
appended to the `config.toml` of the run's `VIBE_HOME`. That home is a **fresh copy** of the
template `ai-agent-setup` wrote (through the `VIBE_HOME_TEMPLATE` job environment variable),
because Vibe writes its state back into the `config.toml` it runs with — the fleet of
an internal Jahia Vibe fleet measured that, and this action copies its answer. A headless Vibe
run keeps the `ask` policy, which refuses instead of asking, so an empty fragment leaves the
agent its read-only defaults. The log files keep the same names and places, so the caller's
artifact upload does not care which harness ran; the cortex checkout is only the working
directory (no cortex skill loads outside Claude Code), and no secret-mask warning applies.

## Timeout

Pass the calling job's `timeout-minutes` unchanged as `job_timeout_minutes`. The action stops
the agent 5 minutes **before** it (`timeout --signal=TERM --kill-after=30s`), so reaching the
budget is a plain step failure: the stream and logs survive, and the caller's artifact upload
still runs. Letting the job timeout hit instead cancels the job mid-step and loses all of that.
The subtraction lives here because GitHub Actions expressions have no arithmetic operators.
Empty (the default) runs the agent with no budget of its own.

## Credentials

Task-specific credentials are **not inputs**: set them as `env:` on the step that uses this
action — they reach the agent's process environment, and the cortex secret mask covers what the
agent reads back. The gateway credentials come from `ai-agent-setup` via `$GITHUB_ENV` and need
nothing here.

## Inputs

| Name | Required | Default | Description |
|---|---|---|---|
| `harness` | no | `claude-code` | `claude-code` or `vibe` — pass what `ai-agent-setup` installed, from the same resolution expression |
| `prompt` | one of the two | `''` | The request given to the agent |
| `prompt_file` | one of the two | `''` | Path of a file holding the request (absolute, or relative to the workspace); spares the YAML quoting of a long prompt |
| `allowed_tools` | yes | — | `--allowedTools` value: everything the agent may use, named explicitly. A Vibe run ignores it |
| `disallowed_tools` | no | `''` | `--disallowedTools` value; a deny rule beats an allow rule, a cloned repository's own settings included. A Vibe run ignores it |
| `vibe_tool_permissions` | no | `''` | Vibe only: the tool policy of the run, a TOML fragment (`[tools.bash]`, `[tools.write_file]`, `[tools.edit]` tables) appended to the run's `config.toml` |
| `model` | yes | — | `--model` value. Claude Code: a gateway alias (`opus`, `sonnet`, `haiku`) or a verbatim model name; empty passes no `--model`, leaving the CLI default, which moves with `claude_code_version`. Vibe: a model `ai-agent-setup`'s `vibe_models` declared; empty runs the first of that list |
| `cortex_path` | yes | — | Absolute path of the cortex checkout, from `ai-agent-setup`'s `cortex_path` output |
| `log_dir` | yes | — | Directory for `agent.prompt.md`, `agent.stream.jsonl`, `agent.stderr.log` (created, passed as `--add-dir`) — upload it as an artifact |
| `permission_mode` | no | `dontAsk` | `--permission-mode` value; headless runs keep `dontAsk` |
| `job_timeout_minutes` | no | `''` | The calling job's `timeout-minutes`, unchanged; see [Timeout](#timeout) |
| `progress` | no | `true` | One line per stream event in the job log while the agent runs; tool results stay out. `false` keeps the step quiet |
| `debug` | no | `false` | Adds `--debug-file`: the debug log lands in `log_dir/agent.debug.log` |

## Outputs

| Name | Description |
|---|---|
| `stream_file` | Path of the stream-json log of the run (`log_dir/agent.stream.jsonl`) |
| `log_dir` | Resolved absolute path of `log_dir` — upload it as an artifact |

## Usage

```yaml
jobs:
  my-duty:
    runs-on: self-hosted
    timeout-minutes: 30
    steps:
      # mtls-tunnel + ai-agent-setup first; setup outputs cortex_path
      - name: Run the duty's agent
        id: agent
        uses: jahia/jahia-modules-action/ai-agent-run@v2
        env:
          MY_SERVICE_TOKEN: ${{ secrets.MY_SERVICE_TOKEN }}
        with:
          prompt_file: .github/prompts/my-duty.md
          # runner.temp is absolute: the single leading / renders the // of an absolute rule.
          allowed_tools: 'Skill,Read,Grep,Write(/${{ runner.temp }}/my-duty-logs/**)'
          model: sonnet
          cortex_path: ${{ steps.setup.outputs.cortex_path }}
          log_dir: ${{ runner.temp }}/my-duty-logs
          job_timeout_minutes: 30

      - name: Upload the agent logs
        if: always()
        uses: actions/upload-artifact@v7
        with:
          name: my-duty-logs
          path: ${{ steps.agent.outputs.log_dir }}
```

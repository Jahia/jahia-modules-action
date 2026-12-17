# ai-agent-run

Runs **one agent** — a Claude Code session from the [cortex](https://github.com/Jahia/cortex)
harness, or a Mistral Vibe session — the way every scheduled AI duty of Jahia runs it, so a new
duty no longer inlines the whole CLI invocation as a raw shell step. The calling workflow stays
the duty: it writes the prompt, names the tool surface and passes the credentials; this action
only runs the agent and keeps the logs. The harness is the one `ai-agent-setup` installed in the
job, which it exports as `AGENT_HARNESS`; the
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
2. Runs the `run.sh` phase of the harness from `cortex_path`, under the budget of
   [Timeout](#timeout). The stream lands in `log_dir/agent.stream.jsonl`, stderr in
   `log_dir/agent.stderr.log`, whichever harness ran, so the caller's artifact upload does not
   care. While it runs, one line per stream event goes to the job log, through the
   `progress.jq` filter of the harness — the text the agent says and each tool it reaches for —
   so a watcher sees the agent moving. Tool results are never printed. `progress: false` keeps
   the step quiet, and a runner without `jq` just loses the lines, never the run.
3. Runs the `after-run.sh` phase of the harness, when it has one: checks of the finished
   session, as warnings.
4. Propagates the agent's exit code, with the last stderr lines on failure.

The harness decides the command line. With `claude-code`, from the cortex checkout so the
harness auto-loads:

```
claude -p "$(cat "$LOG_DIR/agent.prompt.md")" \
  --allowedTools … [--disallowedTools …] --add-dir "$LOG_DIR" \
  --permission-mode … --output-format stream-json --verbose \
  [--debug-file …] [--model …] [--plugin-dir "$CORTEX_MASK_MOD_DIR"]
```

Its after-run phase warns when the stream's init event names no `cortex-secret-mask` mod: the
session then ran with no secret mask, or died before its init event.

With `vibe`:

```
vibe --prompt-file "$LOG_DIR/agent.prompt.md" --output streaming \
  --output-dir "$LOG_DIR" --trust --add-dir "$LOG_DIR" [--time-limit …] [--model …]
```

Vibe takes no tool rule on the command line, so `run.sh` translates the Claude Code tool rules
(`claude_code_allowed_tools` and `claude_code_disallowed_tools`) into a TOML fragment ([table below](#tool-rules-on-vibe)) and appends it to
the `config.toml` of a fresh copy of the `VIBE_HOME` template `ai-agent-setup` wrote. A rule
the translation would hold weaker than asked fails the step with an error naming it.
`vibe_tool_permissions` replaces the translation outright
when set: it is the fragment itself, for a policy the table cannot express. A headless Vibe run
keeps the `ask` policy, which refuses instead of asking, so no rule at all leaves the agent its
read-only defaults. Vibe refuses a path outside its working directories, so `--add-dir` opens
`log_dir`, as it does for Claude Code. The cortex skills load through the `skill_paths` that the prepare phase of
`ai-agent-setup` wrote into the template, so the session sees the harness; `CLAUDE.md` and the
cortex tools do not reach Vibe.

## Tool rules on Vibe

A workflow that runs on both harnesses writes its rules once, the Claude Code way;
[`tool-policy.sh`](../ai-harnesses/vibe/tool-policy.sh) makes the Vibe policy of them. Reserve
`vibe_tool_permissions` for what the table cannot hold.

| Claude Code rule | Vibe |
|---|---|
| `Bash(git status:*)`, `Bash(npm test)`, `Bash(git -C sources/*@* diff)` | `[tools.bash] allowlist_extra`: the text before the first `*`, cut back to a whole word (`git -C`), Vibe's read-only defaults kept; the hook below narrows a wider prefix back to the rule. The table also sets `sensitive_file_patterns = []`: Claude Code has no guard on `.env` reads, and Vibe's makes a recursive `grep`, and its Grep tool, approvable only as the exact command, which a headless run refuses |
| `Bash` alone | `[tools.bash] permission = "always"`, under the deny rules |
| `Bash(git push:*)`, `Bash(git push * --force*)` denied | the hook below; a rule with no `*` but a final `:*` also goes to `[tools.bash] denylist` |
| `Write(/out/**)`, `Edit(/src/*)` | `[tools.write_file]`, `[tools.edit]`: `permission = "ask"` with an `allowlist`. A path rule of `Edit`, allowed or denied, also goes to `[tools.write_file]`, because Claude Code applies it to Write too |
| `Write`, `Edit` alone | the same tables with `permission = "always"` |
| `Write(/path)`, `Edit(/path)`, `Read(/path)` denied | the `denylist` of that tool |
| `WebFetch`, `WebFetch(domain:example.com)` | `[tools.web_fetch]`: `permission = "always"`, or `allowed_domains` |
| `WebFetch(domain:example.com)` denied | `denied_domains` |
| a tool denied alone (`Bash`, `Write`, `Read`, `Skill`, `WebFetch`, `EnterWorktree`, ...) | top-level `disabled_tools` (`enter_worktree` for `EnterWorktree`) |
| `Read`, `Read(/outside/**)`, `Glob`, `Grep`, `Skill`, `WebSearch`, `TodoWrite`, `AskUserQuestion`, `Task`, `Agent` | nothing: Vibe never asks about them |
| a rule on a tool Vibe lacks (`NotebookEdit`) | left out, with a notice: an allow grants nothing, a deny denies nothing that exists |
| anything else | the step fails, and the error names the rule: a `Bash` allow rule with no whole word before its first `*` (`Bash(git*)`), a specifier on a tool Vibe takes none of |

Vibe matches a `[tools.bash]` entry as a command prefix up to a word: `git status` covers
`git status -s`, and `git status *` covers only the literal text `git status *`. So whenever a
`Bash` rule exists, `run.sh` also writes a `hooks.toml` with one strict `pre_tool` hook,
[`bash-guard.py`](../ai-harnesses/vibe/bash-guard.py), which reads the rules from
`bash-rules.json` and matches each command of a shell line as Claude Code does. It refuses a
command that a deny rule matches, after its leading variable assignments and wrappers such as
`timeout` or `env`, and a command that only a prefix wider than its allow rule lets through. It
also refuses a command substitution, which would hide a command from the rules. A command that
no rule names goes on to Vibe's own check, so Vibe's read-only defaults stay. `strict` turns a
failure of the hook into a refusal.

A Vibe glob's `*` crosses `/`, where Claude Code's does not, so `Write(/out/**)` and
`Write(/out/*)` cover the same files on Vibe. When `vibe_tool_permissions` is set together with
the two inputs, the inputs are left out and a notice on the job log says so.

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
| `prompt` | one of the two | `''` | The request given to the agent |
| `prompt_file` | one of the two | `''` | Path of a file holding the request (absolute, or relative to the workspace); spares the YAML quoting of a long prompt |
| `model` | no | `''` | Escape hatch: one model name passed to the CLI as `--model` verbatim, for an experiment that must pin it. Empty (the normal case) runs the model of the job's complexity tier: `ai-agent-setup` resolved it from `models_config` into the `AGENT_MODEL` environment variable — name the tier there, not the model here |
| `cortex_path` | yes | — | Absolute path of the cortex checkout, from `ai-agent-setup`'s `cortex_path` output |
| `log_dir` | yes | — | Directory for `agent.prompt.md`, `agent.stream.jsonl`, `agent.stderr.log` (created, passed as `--add-dir`) — upload it as an artifact |
| `job_timeout_minutes` | no | `''` | The calling job's `timeout-minutes`, unchanged; see [Timeout](#timeout) |
| `progress` | no | `true` | One line per stream event in the job log while the agent runs; tool results stay out. `false` keeps the step quiet |
| **Claude Code** | | | |
| `claude_code_allowed_tools` | yes\* | — | The `--allowedTools` value: the tool rules of the run, in the rule syntax of Claude Code. A Vibe run translates them into its own tool policy ([Tool rules on Vibe](#tool-rules-on-vibe)) |
| `claude_code_disallowed_tools` | no | `''` | The `--disallowedTools` value: the deny rules of the run, in the rule syntax of Claude Code; a deny rule beats an allow rule, a cloned repository's own settings included. A Vibe run translates them the same way |
| `claude_code_permission_mode` | no | `dontAsk` | The `--permission-mode` value; headless runs keep `dontAsk` |
| `claude_code_debug` | no | `false` | Adds `--debug-file`, so the debug log lands in `log_dir/agent.debug.log` |
| **Vibe** | | | |
| `vibe_tool_permissions` | no | `''` | The tool policy of the run, a TOML fragment (`[tools.bash]`, `[tools.write_file]`, `[tools.edit]` tables) appended to the run's `config.toml` in place of the translation of the Claude Code tool rules and its hook; for a rule the translation cannot hold. A `[tools.bash]` entry is a command prefix: `"ls"`, never `"ls *"` |
| **Deprecated** | | | |
| `allowed_tools`, `disallowed_tools`, `permission_mode`, `debug` | no | `''` | The names of the Claude Code inputs before the harness choice, kept so an older caller of `v2` runs unchanged. The `claude_code_*` input wins when both are set. \*`allowed_tools` stands in for `claude_code_allowed_tools` |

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
          claude_code_allowed_tools: 'Skill,Read,Grep,Edit(/${{ runner.temp }}/my-duty-logs/**)'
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

# ai-harnesses

The agent CLIs that [`ai-agent-setup`](../ai-agent-setup) installs and [`ai-agent-run`](../ai-agent-run)
runs, one directory per harness. Both actions hold only the steps common to every harness, and
call the phase scripts of the harness the workflow chose by path: no step of theirs names a
harness. Adding a harness is adding a directory here, and changing how one harness behaves
touches that directory alone.

| Directory | CLI |
|---|---|
| [`claude-code/`](claude-code) | [Claude Code](https://code.claude.com), started from the cortex checkout so the cortex harness loads |
| [`vibe/`](vibe) | [Mistral Vibe](https://mistral.ai), loading the cortex skills through the `skill_paths` of its config |

These are not actions: a consumer calls `ai-agent-setup` and `ai-agent-run`, never a script here.
The actions reach this directory as `$GITHUB_ACTION_PATH/../ai-harnesses`, a path inside the same
checkout of this repository, so a script always comes from the same ref as the action that runs it.

## How a workflow chooses

A workflow passes `harness` to `ai-agent-setup` alone, resolved as
`inputs.harness || vars.AI_AGENT_HARNESS || 'claude-code'`, because a composite action cannot
read the `vars` context. The [README of `ai-agent-setup`](../ai-agent-setup/README.md#choosing-the-harness)
states the three levels. `ai-agent-setup` exports the name as the `AGENT_HARNESS` job environment
variable, and every later step of the job follows it:

- `ai-agent-run` runs the agent on it. Unset, as behind an `ai-agent-setup` that predates the
  switch, it means `claude-code`.
- [`ai-issue-agent/run`](../ai-issue-agent/run) runs on every harness: it calls the `run.sh`
  and the `progress.jq` of the harness, as `ai-agent-run` does.
- [`ai-pr-review`](../ai-pr-review), [`ai-incident-triage`](../ai-incident-triage) and
  [`ai-bug-scoring`](../ai-bug-scoring) run on every harness too. Each keeps its own CLI call on
  `claude-code`, and runs the session of any other harness through `run.sh` and `progress.jq`.
- The triage of [`ai-issue-agent/triage-dispatch`](../ai-issue-agent/triage-dispatch) runs on
  the harness of its job too: `jahia-ai-triage decide` on `claude-code`, and the `run.sh` of
  `vibe` with the prompt of the tool on `vibe`.

[`resolve.sh`](resolve.sh) turns a name into the directory of the harness. It refuses a name that
is not a directory here holding `install.sh` and `run.sh`, and its error lists the names it
accepts.

## The phases

Each phase is a bash script that the action runs with `bash`, so no file mode matters. A phase
the harness has no use for is left out, where the table allows it.

| Script | Required | Run by | Working directory | Job |
|---|---|---|---|---|
| `install.sh` | yes | `ai-agent-setup`, first | the workspace | Install the CLI, configure its credentials |
| `prepare.sh` | no | `ai-agent-setup`, after the cortex checkout | the cortex checkout | Whatever the CLI needs in that checkout |
| `smoke.sh` | no | `ai-agent-setup`, last, unless `skip_smoke_tests` | the cortex checkout | Fail on a broken setup before any duty starts |
| `run.sh` | yes | `ai-agent-run`, `ai-issue-agent/run`, `ai-pr-review` (except on `claude-code`) | the cortex checkout | Run one headless session |
| `after-run.sh` | no | `ai-agent-run`, once the session ends | the cortex checkout | Check the finished session; warnings only, its exit status is ignored |
| `progress.jq` | no | `ai-agent-run`, `ai-issue-agent/run` and `ai-pr-review` (except on `claude-code`), as `jq -Rr --unbuffered -f` over the stream | — | One job-log line per stream event; never print a tool result |

### What a phase reads

Every input of the action reaches the phase as `INPUT_<NAME>`, upper case, such as
`INPUT_CLAUDE_CODE_VERSION`. A phase reads the inputs it knows and ignores the rest, so an input
of one harness costs another nothing. A new input of a harness is declared on the action, and
added to the `env` of the step that runs the phase.

An install phase also reads the model policy that the "Resolve the models" step of
`ai-agent-setup` exported to the job environment: `AGENT_MODEL` (the model of the job's
complexity tier) for every harness, the `ALIAS_HAIKU_MODEL`/`ALIAS_SONNET_MODEL`/`ALIAS_OPUS_MODEL`
trio (Claude Code's three aliases, one per tier) for `claude-code` alone, and
`VIBE_ALLOWED_MODELS` (the unique models of the tier table, as a JSON list, the form Vibe itself
reads from that variable as its `allowed_models` setting) for `vibe` alone. No phase names a model of its own; the policy reaches it resolved.

`run.sh` and `after-run.sh` also get:

| Variable | Value |
|---|---|
| `PROMPT_FILE` | The prompt, `log_dir/agent.prompt.md` |
| `LOG_DIR` | The resolved `log_dir`, which the caller uploads |
| `STREAM_FILE` | `log_dir/agent.stream.jsonl` |
| `AGENT_MODEL` | The `model` input; empty means the default of the harness |
| `BUDGET_MINUTES` | The wall clock of the session, empty for none |

### What a phase must leave

`install.sh` puts the CLI on the `PATH` of the job (`$GITHUB_PATH`), and writes to `$GITHUB_ENV`:

- `AGENT_CLI_VERSION`: the version the CLI prints, which becomes the `agent_version` output.
- `AGENT_USES_GATEWAY`: `true` when the CLI talks to the LiteLLM gateway, so the action checks that
  the gateway is reachable, or `false` on an opt-in vendor credential.

`run.sh` writes the session stream to stdout and its diagnostics to stderr: the action sends the
first to `agent.stream.jsonl` and the second to `agent.stderr.log`. Its file descriptor 3 is the
job log, for a notice that must reach a reader. The budget signal of the action must reach the
CLI itself: `run.sh` ends with `exec` of the CLI, or passes the signal on. The action owns the
budget (`timeout` at `BUDGET_MINUTES`), the exit code and the error lines, the same for every
harness.

A caller may also set `AGENT_CONTINUE_CHECK`, a command line that `run.sh` runs with `bash -c`
when the CLI exits 0: its exit 0 says the work of the session remains. A harness that can resume
a session resumes it then; `vibe` does, and `claude-code` ignores the variable.

## claude-code

The phases are those of the Claude Code path that `ai-agent-setup` always had: the native
installer, the gateway or OAuth credentials, the cortex telemetry environment, mise, the
`cortex-secret-mask` mod and the pre-trust of the checkout in `prepare.sh`, then a hello world and
the `cortex-selftest` token in `smoke.sh`. `after-run.sh` warns when the stream's init event names
no secret mask.

## vibe

`install.sh` installs the `mistral-vibe` package as a [uv](https://docs.astral.sh/uv/) tool, and
uv itself when the runner lacks it. The tool gets an environment of its own, with a Python 3.12
that uv fetches when the runner has none, so the install needs neither root nor the
`python3-venv` package that runner images lack. The pin is a pip version. Vibe reads its provider from the
`config.toml` of its `VIBE_HOME`, not from the environment, so the same phase writes that file:

- One provider: the Mistral API at `vibe_mistral_base_url` with `vibe_mistral_api_key`, or, with
  no key, the OpenAI-compatible `/v1` route of the LiteLLM gateway.
- One `[[models]]` block for each name of the model list `ai-agent-setup`'s "Resolve the
  models" step exported as `VIBE_ALLOWED_MODELS` (the unique models of the tier table), because
  Vibe runs only a model its `config.toml` declares. `active_model` is the model of the job's
  complexity tier, `AGENT_MODEL`, and the first of the list when the job named no tier.
- Telemetry, update checks, connectors, MCP and notifications off, and no automatic approval, so
  a CI agent calls the model and nothing else. These keys follow the locked worker template of an
  internal Jahia Vibe fleet.

Vibe writes its state back into the `config.toml` it runs with: a model change is saved, and it
edits tool lists. The file is therefore a **template**, exported as `VIBE_HOME_TEMPLATE`, and
`run.sh` and `smoke.sh` each copy it to a fresh directory. `run.sh` appends the tool policy of the
run to its copy: the `vibe_tool_permissions` fragment when given, else what
[`tool-policy.sh`](vibe/tool-policy.sh) makes of the Claude Code rules `claude_code_allowed_tools`
and `claude_code_disallowed_tools` (a helper the phase calls, not a phase; the
[README of `ai-agent-run`](../ai-agent-run/README.md#tool-rules-on-vibe) holds the table). Vibe
holds a `Bash` rule only as a command prefix, so with the translation `run.sh` also writes the
`hooks.toml` of the copy: a strict `pre_tool` hook, [`bash-guard.py`](vibe/bash-guard.py), that
matches each shell command against the `Bash` rules as Claude Code does. Its tests run with
`python3 -m unittest discover -s ai-harnesses/vibe/tests`. `run.sh` passes `--add-dir` for
`$LOG_DIR`, `/tmp`, `~/.cache` (the Cypress binary) and `$GITHUB_WORKSPACE`, because Vibe refuses
a path outside its working directories, where Claude Code has no such check on a shell command.
It also passes `--time-limit` one minute below
the budget, so Vibe closes the session itself before the action stops it.

A headless Vibe session ends at the first reply with no tool call, even with work left. `run.sh`
therefore starts the session under a known `--session-id`, and runs the CLI as a child whose
budget signal it passes on. When the CLI exits 0 with two minutes of the budget left, and
`AGENT_CONTINUE_CHECK` says the work remains, it runs `vibe --resume <id>` with a short prompt to
continue, at most three times, each with the time that remains as its `--time-limit`. Each run
rewrites `export.json`, so `run.sh` keeps the one before a resume as `export.<n>.json`. Its tests
run a stub CLI, in `tests/test_run.py`. At the end, `run.sh` writes what each background
process of the session printed, which the session journal keeps as raw segments, to
`processes/<process id>.log` in `$LOG_DIR`, without its terminal escapes.

Claude Code loads the `.claude/skills/` of the cortex checkout by itself; Vibe reads skills from
the `skill_paths` of its `config.toml` and from no project directory of that layout. `prepare.sh`
therefore writes that key at the top of the template, with the absolute path of the checkout, so
every copy of the template loads the cortex skills: the run's, and the smoke test's, which starts
outside the checkout. `smoke.sh` then proves it the way the Claude Code one does: after the hello
world, a session must return the `cortex-selftest` token. No `after-run.sh`: there is no secret
mask to check for. The instructions of the checkout (`CLAUDE.md`) and its tools (`mise`) do not
reach Vibe yet.

## Adding a harness

1. Add a directory with `install.sh` and `run.sh`, and the optional phases it needs.
2. Declare its inputs on `ai-agent-setup` or `ai-agent-run`, and add each to the `env` of the
   step that runs the phase, as `INPUT_<NAME>`.
3. Add it to the table at the top of this file, and to the `harness` choice of
   [`test-ai-agent-run.yml`](../.github/workflows/test-ai-agent-run.yml), then dispatch that
   workflow on the branch with the new harness.

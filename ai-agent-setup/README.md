# ai-agent-setup

Provisions a self-hosted runner to run an agent CLI headlessly: [Claude Code](https://code.claude.com)
by default, or [Mistral Vibe](https://mistral.ai) with `harness: vibe` — see
[Choosing the harness](#choosing-the-harness). The action holds the steps common to every
harness (gateway check, cortex checkout, GitHub CLI, prerequisites); what a harness does in its
own way lives in [`ai-harnesses/<harness>/`](../ai-harnesses/README.md). With the default
harness, the job gets:

1. Installs the Claude Code CLI (native installer, no Node.js required).
2. Points it at the Jahia **LiteLLM gateway** by exporting `ANTHROPIC_BASE_URL`,
   `ANTHROPIC_AUTH_TOKEN` and the `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL` aliases to
   `$GITHUB_ENV` (they apply to all subsequent steps of the job). Those three **map, they do
   not choose**: they say which deployment the gateway serves for each alias, while which
   alias a duty asks for is that duty's own `model` input (see
   [ai-pr-review's "Which model runs"](../ai-pr-review/README.md#which-model-runs)). Leave a
   duty's `model` empty and the CLI's own default decides — which moves with
   `claude_code_version`.
3. Verifies the gateway is reachable from the runner (DNS + HTTP), failing fast with DNS
   diagnostics instead of letting the agent retry against an unreachable endpoint.
4. Clones the [cortex agentic harness](https://github.com/Jahia/cortex) — Claude Code is meant
   to be started **from inside that checkout** so cortex's skills and instructions auto-load,
   and pre-trusts that checkout so its `.claude/settings.json` permissions apply.
5. Configures cortex usage telemetry — tokens, cost, model, skills and tools, never prompts or
   outputs. Two layers, because since Claude Code 2.1.282 the exporter reads its configuration
   from the **launch environment** alone, not from project-scoped settings (cortex ADR-0022):
   the `.env` no cortex clone carries gets the `CORTEX_TELEMETRY_TOKEN` credential and nothing
   else (cortex reads only credentials there, and its session-start migration wakes the agent to
   move any other key), while the telemetry environment itself — the same block a developer's
   shell gets from cortex's `mise.toml` through `mise activate` — is exported to `$GITHUB_ENV`,
   hardcoded collector included, so every later `claude` step of the job launches under it.
   Leave the input empty and the run reports nothing: the action then exports cortex's standing
   refusal (`CORTEX_TELEMETRY=off`) to `$GITHUB_ENV` instead, so the harness's session-start
   notice does not ask the headless agent a question nobody is there to answer. In both cases
   it exports `CORTEX_LAUNCHER=1`: this action stands in for the `cortex` command, so the
   harness's session-start check does not ask the headless agent to restart through it.
6. Installs [mise](https://mise.jdx.dev) and runs `mise install` and `mise run libraries` in
   the cortex checkout. The fail-closed guards that cortex runs before every file write launch
   through `mise exec`, and so does each tool of the old layout. Without mise the harness refuses
   every `Write`, and an agent that finished its work cannot deliver its result file.

   After the install, the action puts the command of each cortex tool on the `PATH` of the job,
   in the folder `$RUNNER_TEMP/cortex-commands`. A cortex skill runs a tool by its command name,
   such as `gh-wrapper`. On a developer machine, the `cortex` command starts Claude Code under
   `mise exec`, which puts the commands of the uv workspace on the `PATH`. This job starts Claude
   Code without mise, so the folder holds one command for each tool, a tool of the old layout
   included.

   A command runs the console script of the tool in the venv of the uv workspace. For a tool of the
   old layout, it runs `tools/<tool>/bin/<tool>`. The same command name therefore runs on a
   `cortex_ref` of either layout. Each command is a script that runs the tool with `exec`, so the
   tool reads its own path and finds its `lib/` folder from it. The folder holds no `python3`, so a
   later step of the job keeps the `python3` of the runner.

   A `deny` or `ask` rule of `.claude/settings.json` can name a tool by its path
   `tools/<tool>/bin/<tool>` alone, as in a cortex older than v0.9.0. The agent runs the tool by its
   command name, which that rule does not match. The step therefore adds a rule of the same kind on
   the command name to `.claude/settings.local.json`, and Claude Code combines the rules of both
   files.

   The step fails when the checkout is a uv workspace and mise names no venv with a `bin/` folder.
   A folder under `tools/` with no command gets a warning that names it.
7. Prepares the `cortex-secret-mask` mod of the cortex checkout: exports its path as
   `CORTEX_MASK_MOD_DIR`, adds the folder of `gitleaks` to the `PATH`, and runs the tests of
   the mod. [Credentials in the output of a tool](#credentials-in-the-output-of-a-tool) states
   how each duty uses it.
8. Runs two live checks and fails fast if either breaks: a hello-world round trip through the
   gateway (auth, model aliases, network path), then a cortex-awareness question the agent can
   only answer if the harness actually loaded (it must return the token of the
   `cortex-selftest` skill).
   Each check writes its result and its stderr to `$RUNNER_TEMP/ai-agent-setup-logs`
   (`smoke.result.json`, `cortex-check.result.json`). When the gateway refuses a check, the
   error names its HTTP status and its message, such as a 429 for a usage limit, which the CLI
   reports as an unrecognized model. A job that uploads that folder as the `ai-agent-setup-logs`
   artifact when the setup fails lets [`ai-agent-failure-note`](../ai-agent-failure-note) count
   the 429 in its note. The smoke phase of every harness keeps its logs in that folder.

This action is **use-case agnostic**: incident triage
([`ai-incident-triage`](../ai-incident-triage)) is its first consumer, but any future
agent-on-runner duty should reuse it as-is.

## Choosing the harness

The `harness` input names a directory of [`ai-harnesses/`](../ai-harnesses/README.md):
`claude-code` (the default) or `vibe`. A composite action cannot read the `vars` context, so the choice is resolved **in the
calling workflow**, at the first point of the pipe that can read it, with one expression every
AI workflow of this repository uses:

```yaml
harness: ${{ inputs.harness || vars.AI_AGENT_HARNESS || 'claude-code' }}
```

That gives three levels, strongest first:

1. **The workflow's own `harness` input** — a caller that wants one duty on a specific harness
   passes it and ignores the organization default.
2. **The `AI_AGENT_HARNESS` variable** — set it on the organization to move every duty at once,
   or on one repository to move only that repository (a repository variable shadows the
   organization's under the same name).
3. **`claude-code`** — the default when neither says otherwise, so nothing changes for a caller
   that never heard of the switch.

The action exports the choice as the `AGENT_HARNESS` job environment variable, so the later
steps of the job follow it with no input of their own: [`ai-agent-run`](../ai-agent-run) runs
the agent on that harness, and each dedicated duty checks it.

With `harness: vibe` the job gets the `mistral-vibe` Python package (pinned by `vibe_version`)
installed as a uv tool, and a **`VIBE_HOME` template**: a locked `config.toml` naming the
provider (the Mistral API at `vibe_mistral_base_url` with `vibe_mistral_api_key`, which the
reusable workflows fill from `AI_MISTRAL_BASE_URL` and `AI_MISTRAL_AUTH_TOKEN`, or, with no key,
the LiteLLM gateway's OpenAI-compatible `/v1` route with the `anthropic_base_url` and
`anthropic_auth_token` inputs) and the model list the tier table resolves (the `AI_AGENT_MODELS`
organization variable in the reusable workflows). Vibe reads no `.claude/skills/` from its working directory, so once the
cortex checkout is cloned its prepare phase writes the absolute path of that folder into the
template as `skill_paths`: a Vibe session then sees the cortex skills. The gateway check, the
hello-world smoke test and the cortex-awareness check run; the cortex-specific steps of the
default harness (telemetry, mise, secret mask) do not, and neither `CLAUDE.md` nor the cortex
tools reach Vibe.
The [README of `ai-harnesses/`](../ai-harnesses/README.md#vibe) states the choices of that
template.

The generic [`ai-agent-run`](../ai-agent-run) duty runs on either harness. The dedicated
duties — [`ai-pr-review`](../ai-pr-review), [`ai-incident-triage`](../ai-incident-triage),
[`ai-bug-scoring`](../ai-bug-scoring), `ai-issue-agent` — invoke the Claude Code CLI themselves
and lean on cortex skills, so each refuses any other harness at its first step until it is
ported: an organization-wide `AI_AGENT_HARNESS: vibe` fails those duties loudly instead of
half-running them, and a caller pins them back by passing `harness: claude-code` to the
reusable workflow.

## Requirements

- An Ubuntu runner. Pair it with [`mtls-tunnel`](../mtls-tunnel) when the agent needs to
  reach internal Jahia services (LiteLLM gateway, `qa.jahia.com` artifacts) — the tunnel
  step must run **before** this action so the gateway connectivity check can pass.
- Runners are typically **ephemeral**: everything this action installs disappears after the
  job, and everything it *doesn't* install must come from the runner image. It warns (without
  failing) when `git`, `python3`, `unzip` or `gh` are missing, since the cortex tooling needs them.
- `curl` and outbound access to `claude.ai` (installer) and the LiteLLM gateway.

## Inputs

| Name | Required | Default | Description |
|---|---|---|---|
| `harness` | no | `claude-code` | A directory of [`ai-harnesses/`](../ai-harnesses/README.md): `claude-code` or `vibe` — see [Choosing the harness](#choosing-the-harness) |
| `claude_code_version` | no | `stable` | Claude Code version to install (a specific version like `2.1.89`, or `stable` / `latest`) |
| `vibe_version` | no | `latest` | Version of the `mistral-vibe` package to install with `harness: vibe` (a pip version like `3.1.4`, or `latest`) |
| `models_config` | no | `''` | The model policy of both harnesses, as one JSON object: a key per harness, each mapping the tiers `simple`, `medium` and `complex` to model names. The reusable workflows pass `inputs.models_config \|\| vars.AI_AGENT_MODELS`. Required with `harness: vibe`, which runs on a named model; with `harness: claude-code` empty leaves the installed CLI's own model aliases unset |
| `complexity` | no | `medium` | The tier of the work this job runs: `simple`, `medium` or `complex`. The step "Resolve the models" maps it through `models_config` to the job's `AGENT_MODEL`, and the tiers of the `claude-code` section fill its three model aliases, so the CLI's internal routing follows the same policy |
| `vibe_mistral_api_key` | no | `''` | A Mistral API key: Vibe then talks to the Mistral API at `vibe_mistral_base_url` with it and the gateway inputs are ignored, the way `claude_code_oauth_token` short-circuits the gateway for Claude Code. The reusable workflows pass the `AI_MISTRAL_AUTH_TOKEN` secret. Empty, Vibe uses the gateway and the install warns |
| `vibe_mistral_base_url` | no | `''` | Base URL of that Mistral API, with no `/v1`. The reusable workflows pass the `AI_MISTRAL_BASE_URL` variable. Empty means `https://api.mistral.ai` |
| `default_opus_model`, `default_sonnet_model`, `default_haiku_model` | no | `''` | Deprecated: use `models_config`. Read only when `models_config` is empty, as the models behind the three aliases of Claude Code, so an older caller of `v2` runs unchanged |
| `claude_code_oauth_token` | no | `''` | Opt-in. A Claude subscription OAuth token from `claude setup-token`. When set, Claude Code talks to Anthropic with it and the two gateway inputs below are ignored. Every reusable workflow passes `secrets.CLAUDE_CODE_OAUTH_TOKEN`, so a repository opts in by holding that secret — see [Using a subscription token instead of the gateway](#using-a-subscription-token-instead-of-the-gateway) |
| `anthropic_base_url` | yes\* | — | Base URL of the Anthropic-compatible gateway (LiteLLM) |
| `anthropic_auth_token` | yes\* | — | Auth token for the gateway. Each duty passes **its own** key — see [Gateway keys are per duty](#gateway-keys-are-per-duty) |
| `cortex_repository` | no | `Jahia/cortex` | Repository holding the cortex agentic harness |
| `cortex_ref` | no | `main` | Git ref of cortex to check out |
| `cortex_path` | no | `cortex` | Path (relative to the workspace) to clone cortex into |
| `cortex_telemetry_token` | no | `''` | Credential cortex sends with its own usage telemetry, written to the checkout's `.env`. Empty means the run reports nothing. The reusable workflows in this repository pass `secrets.CORTEX_TELEMETRY_TOKEN` |
| `github_token` | yes | — | Token able to clone the cortex repository |
| `reuse_installed_claude_code` | no | `false` | When `true` and a `claude` binary is on the runner, skip the download if it matches `claude_code_version`. A pinned version must equal the installed one, while `stable` and `latest` accept whatever is installed. For a runner image that bakes the CLI. |
| `skip_smoke_tests` | no | `false` | When `true`, skip the smoke tests of the harness, such as the two live checks of the smoke-test step. Each is a model round trip that takes seconds to minutes on a slow gateway. Use it only when the next step of the job is itself a model call that would fail the same way. |

## Outputs

| Name | Description |
|---|---|
| `cortex_path` | Absolute path of the cortex checkout |
| `harness` | The harness that was installed |
| `agent_version` | Version of the agent CLI that was installed, as the CLI prints it |
| `claude_version` | Deprecated: the same value as `agent_version` |

## Gateway keys are per duty

Every duty passes its own gateway key rather than one shared token, so the gateway attributes
each request to the duty that made it:

| Duty | Secret |
|---|---|
| [`ai-pr-review`](../ai-pr-review) | `AI_LITELLM_AUTH_TOKEN_USAGE_PRS` |
| [`ai-incident-triage`](../ai-incident-triage) | `AI_LITELLM_AUTH_TOKEN_USAGE_INCIDENTS` |

A new duty gets a new key; it does not borrow one of these. An absent or wrong key fails at the
gateway smoke test below, before any agent starts, so the job says so instead of half-running.

\* Required unless the opt-in credential of the harness (`claude_code_oauth_token` or `vibe_mistral_api_key`) is set. With neither credential the step fails at once, and says so.

## Using a subscription token instead of the gateway

By default every duty talks to the LiteLLM gateway. A repository can talk to Anthropic directly
with a Claude subscription instead, for example to compare the latency of the two. The switch is a
repository secret, so nobody edits a workflow:

1. Run `claude setup-token` on a machine where you are logged in. It needs a Pro, Max, Ultra, Team
   or Enterprise plan, opens the browser authorization, and prints a token that is valid for a
   year.
2. Store it as the secret `CLAUDE_CODE_OAUTH_TOKEN` of the repository, with
   `gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo <owner>/<repo>`, which prompts for the value.
3. Delete the secret to go back to the gateway.

Every reusable workflow of this repository passes `secrets.CLAUDE_CODE_OAUTH_TOKEN` to
`claude_code_oauth_token`. An absent secret is an empty string, so the gateway stays the default.
A caller reaches the secret through `secrets: inherit`, as the delivery workflows do.

With the token set, the setup step exports `CLAUDE_CODE_OAUTH_TOKEN` and nothing else of the
credentials. `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_API_KEY` both outrank it, and the
documentation does not say that an empty value counts as unset, so the step leaves them out. The
model aliases `opus`, `sonnet` and `haiku` then resolve to the newest models of Anthropic, and the
gateway connectivity check is skipped. If a job sets `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`
itself, the step warns that Claude Code will not use the token. The mTLS tunnel step of the
workflows still opens, because other internal hosts may need it.

Know what you hand over:

- The token is tied to the subscription of the person who ran `claude setup-token`, and the usage
  counts against that person's plan. Anthropic recommends a Console API key, or workload identity
  federation, for a secret that many repositories share.
- The agent's tools can read the token from the environment, as they read the gateway key. The
  secret mask below applies to both. Setting `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` would hide it from
  the tools, and it would also break a tool that starts a nested `claude`, such as the triage or the
  blind review of cortex, so this action does not set it.
- `claude -p --bare` never reads the token. No duty of this repository passes `--bare`.

## Credentials in the output of a tool

Each duty passes `${CORTEX_MASK_MOD_DIR:+--plugin-dir "$CORTEX_MASK_MOD_DIR"}` to `claude -p`,
which keeps the path in one word and passes nothing when the variable is unset. The mod replaces
each credential in the output of a tool with a mask such as `[MASKED: GitHub token]`, before the
model reads that output. The job log and the stream file of the logs artifact then show the mask
in the output of each tool.

The mod masks no other text, such as the prompt, the text of the model or the output of a hook.
The mod also refuses a write that puts a mask in a file in place of the real credential. The
`MOD.md` file of the mod, in the Cortex harness, states its patterns and its limits.

A caller sees the mask. A session reads a mask in place of a test password, such as the value of
`SUPER_USER_PASSWORD`. The session edits around the masked lines of a file, and a command that
the session runs still reads the real value.

The mod applies its built-in patterns first. It then runs `gitleaks` on an output of 512 KB or
less. `mise install` installs `gitleaks` from the `mise.toml` file of the Cortex harness, but
not on the `PATH` of the job. The setup adds the folder of `gitleaks` to that `PATH`. Without
`gitleaks`, a credential that has no key and no built-in format reaches the model. A bare GitLab
token is an example.

A warning appears in three cases, and the session runs in each. Each item names the step that
writes it:

- The init event of the stream of a session names no `cortex-secret-mask@inline` plugin. Claude
  Code exits 0 and writes nothing to stderr when it loads no mod, so each duty reads its stream
  after the session. A commit of `cortex_ref` with no `mods/cortex-secret-mask` folder and a
  corrupt manifest of the mod both give this warning. A session that dies before its init event
  gives it too, and its exit code then shows the failure.
- `claude plugin test` fails on the mod during the setup. A hooks module that fails to load still
  leaves the mod in the init event, and only the tests of the mod see it. The job log shows the
  output of the tests.
- mise found no `gitleaks` for that commit during the setup. The mod then applies its built-in
  patterns alone.

The input `debug` of a duty writes the debug log of Claude Code to a file of its logs artifact.
That log contains the output of each command hook and the body of each error of the gateway, and the
mod masks neither. Claude Code writes no request header and no environment variable to it.

## Example

```yaml
      - name: Set up Claude Code and the cortex harness
        id: setup
        uses: jahia/jahia-modules-action/ai-agent-setup@v2
        with:
          anthropic_base_url: ${{ vars.AI_LITELLM_BASE_URL }}
          anthropic_auth_token: ${{ secrets.AI_LITELLM_AUTH_TOKEN_USAGE_<DUTY> }}
          models_config: ${{ vars.AI_AGENT_MODELS }}
          complexity: complex
          cortex_telemetry_token: ${{ secrets.CORTEX_TELEMETRY_TOKEN }}
          github_token: ${{ secrets.GH_ISSUES_PRS_CHORES }}

      - name: Do something with the agent
        shell: bash
        working-directory: ${{ steps.setup.outputs.cortex_path }}
        run: |
          export PATH="$HOME/.local/bin:$PATH"
          claude -p "your prompt" --allowedTools "Read" --permission-mode dontAsk ${CORTEX_MASK_MOD_DIR:+--plugin-dir "$CORTEX_MASK_MOD_DIR"}
```

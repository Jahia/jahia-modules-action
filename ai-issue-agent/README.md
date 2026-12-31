# AI Issue Agent — guard, lock and session log

Mentioning the AI agent account (`jahia-ai` by default) in a fresh comment on an issue or a
pull request — `@jahia-ai do something` — asks for an agent session on it; assigning the
account changes nothing. Once the guard admits a session it reacts 👍 on the triggering comment:
the sign that what the comment asks is being handled. It also clears the
`🧠 Human needed !` escalation label when the issue carries it — a fresh mention means a
human answered — and the session's own `escalate` puts it back when the issue still
needs a person. The guard also creates that label in the repository when it is missing,
because `gh-wrapper issue edit --add-label` refuses a missing label. This package holds the
deterministic (LLM-free) spine of that duty — the **check-request** guard that decides
whether a session is owed, and the **finalize** closer that settles the session afterwards —
plus the **run** action that executes the agent session itself: pre-fetched issue context,
a barebone prompt (`run/prompt.md`, the substance lives in cortex skills), the Claude Code
CLI under a strict tool allowlist whose issue writes run through the commands the cortex
`jahia-issue-agent` skill names, and a token-free sidecar writing progress into the
session's task comment, above its footer. The roadmap lives in the AI Issue Agent PRD, in Jahia's internal
Cortex harness.

## Requirements

- The `AI_AGENT_GH_ISSUES_PRS_CHORES` secret (the AI agent account's token), inherited by
  the reusable workflow — the same secret the AI PR review and AI TL;DR duties already use.
- The `AI_AGENT_GPG_KEY`, `AI_AGENT_GPG_KEY_ID` and `AI_AGENT_GPG_KEY_PASSPHRASE` secrets,
  with the same repository access. They hold a GPG key whose user ID is `jahia-ai@jahia.com`,
  a verified email of the `jahia-ai` account, and whose public key is on that account. The
  run action signs each commit of the session with this key, and GitHub then marks the commit
  verified. Without these secrets, the commits carry no signature, and a branch with
  `required_signatures` refuses to merge them.
- Optional, for a reproduction on a local Jahia: the `AI_AGENT_GITHUB_PACKAGES_READ_TOKEN`
  secret, a read-only token that pulls the private Jahia images of ghcr.io as `jahia-ai`, and the
  `JAHIA_LICENSE_8X_FULL` secret, the base64 license of the shared integration tests, valid
  24 hours. Before the session, the run action logs docker in to ghcr.io and writes the license
  to `local/jahia-license.xml` in the cortex checkout, with `JAHIA_LICENSE_FILE` naming it, so a
  cortex Jahia lab starts on the default `jahia-ee-dev` image with the license. The environment
  of the session holds neither secret, but the docker configuration of the runner holds the
  token and the agent can read it. Without them, a lab runs a public image of Docker Hub on its
  free license. The prompt tells the agent to start a lab with
  `--set JAHIA_MEM_LIMIT=6g`, because the 4g default of a cortex lab runs out of memory during
  the import of a demo site.
- Events: consumers forward every `issue_comment` event to `reusable-ai-request.yml`
  through the synced `delivery-ai-request.yml`; its gate filters cheaply, and this guard
  re-checks authoritatively.

## On a pull request

GitHub raises the same `issue_comment` event for a comment on a pull request, and the issues
API serves a pull request by its number, so a session on a pull request runs the same guard,
lock, status comment and finalize as one on an issue. The differences:

- The guard admits a pull request only when its head branch lives in the same repository.
  A fork's head is code nobody in the organization vetted, which the session would check out
  on a runner holding the agent's secrets, and the agent could not push to it anyway. The
  refusal is a notice in the run log only.
- The pre-fetched context adds `pull-request.md` (head and base branches, head commit,
  changed files) and `reviews.md` (the reviews and the inline review comments), and the
  prompt tells the agent that a code change is an iteration on that pull request.
- Board hygiene and the self-assignment are skipped: the board tracks issues, and a pull
  request already has an author who owns it.

The AI PR review is a separate duty: requesting `jahia-ai` as a reviewer still starts it,
through the same `reusable-ai-request.yml`.

## The overall-status comment

All state lives on the issue itself, in one comment the guard creates on first touch —
wherever the thread stands at that moment. The comment has three parts: an identity marker
(never changes — it is how every run finds the comment again), a machine-readable state
block (one line of JSON inside an HTML comment, rewritten on every state change), and a
short human-readable summary regenerated from the state on every write.

```markdown
<!-- cortex-issue-agent-status -->
<!-- cortex-issue-agent-state
{"version":1,"firstRunAt":"2026-10-23T14:00:00.000Z","lock":{"runId":42,"runUrl":"https://github.com/Jahia/sandbox/actions/runs/42","lockedAt":"2026-10-23T14:00:00.000Z"},"sessions":[{"runId":42,"runUrl":"https://github.com/Jahia/sandbox/actions/runs/42","trigger":"mentioned","startedAt":"2026-10-23T14:00:00.000Z","endedAt":null,"seconds":null,"outcome":null}]}
-->

🤖 **AI Issue Agent — overall status**

Session #1 in progress — [run](https://github.com/Jahia/sandbox/actions/runs/42)

| Session | Trigger | Started (UTC) | Duration | Outcome |
|---|---|---|---|---|
| [#1](https://github.com/Jahia/sandbox/actions/runs/42) | mentioned | 2026-10-23 14:00 | — | in progress |

_This comment tracks all agent activity on this issue; the agent runtime keeps it up to date._
```

Schema (`version: 1`):

| Field | Meaning |
| --- | --- |
| `firstRunAt` | ISO-8601 timestamp of the first session on this issue. |
| `lock` | `null` when free, else `{runId, runUrl, lockedAt}` of the session in flight. |
| `sessions` | One entry per session: `{runId, runUrl, trigger, startedAt, endedAt, seconds, outcome}`. |

A state block written before the agent-time budget was retired may also carry
`budgetSeconds`, `ledgerSeconds` and `budgetExhaustedNotedAt`; they are ignored and
preserved.

## Lock semantics

The **mutual exclusion is the workflow's concurrency group on the guard job** (one guard at
a time per issue); the lock in the comment is that mutex's durable record between runs. A
trigger arriving while the lock is held is **silently prevented** — no agent job, no
comment, no reaction (by design: duplicates must leave no trace). A lock whose `lockedAt`
is older than the agent job's `timeout_job` plus a 10-minute margin belonged to a run that
could not finalize (hard-cancelled job, dead runner): the next guard reclaims it with a
log warning. Finalize releases only its own lock, never a foreign one.

## Session durations

A session's `seconds` run from the agent job's first step (which stamps the epoch) to the
finalize step — runner queue time never counts, environment setup does. The durations are a
record in the session table, nothing more: no cumulative cap follows from them. What bounds
a session is the timeout the triage gives it.

## Board hygiene

The **project-hygiene** action runs at the start of every agent session: it attaches the
issue to the delivery board (an organization ProjectsV2, `project_url`), sets `Priority`
to its configured value every time, sets `Status` to what the session is about to do, and
gives `Squad` a default value only when no squad owns the issue yet — an assigned squad is
never overwritten. It is idempotent, and it fails loud with the board's actual fields and
options when the board does not match, so a renamed option is a readable annotation rather
than a silent no-op. The token it needs carries organization project scope — the chores
token the `add-to-project` jobs already use, not the agent account's issue token.

## Dispatched sessions

The triage that builds a payload can also refuse a request that directs harm, such as the
exposure of a secret: the `triage-dispatch` action then outputs `refused` instead of dispatching,
nothing runs, and the triage's own aftermath posts the `refusal_reason` on the
thread. The screen lives in the `jahia-ai-triage` skill of cortex.

`.github/workflows/reusable-ai-agent-execution.yml` runs one session detached from the guard.
A caller started by `workflow_dispatch`, such as the synced `delivery-ai-agent.yml` of
`Jahia/.github`, passes two inputs: `payload`, a JSON object, and `prompt`, a text. The workflow
has two jobs. The `plan` job first refuses a run whose actor is not the agent account: the
triage dispatches with the agent account's token, so that actor proves the request went through
`reusable-ai-request.yml`, and no payload built by another account runs, whatever it contains. A
repository can admit an external orchestrator that runs its own screen and triage, such as the
agents-fleet executor: the caller passes its logins through the `trusted_dispatchers` input,
wired to the `AI_AGENT_TRUSTED_DISPATCHERS` repository variable, and an empty list keeps the
agent account as the only admitted dispatcher. A
test dispatches with the same token. The job then validates the payload with the
`parse-dispatch` action of this directory, whose tests are in `__tests__/validatePayload.test.ts`.
The job of the payload's `trigger` then runs on the labels of the runner flavour and with the
timeout that the payload names, because `runs-on` and `timeout-minutes` cannot be computed from a
JSON string inside the job that uses them. A `mention` runs the `agent` job, a `review` runs the
`ai-pr-review` action, each with the steps of its former
inline job; only the `agent` job finalizes a lock.

### Runner flavours

`src/runners.ts` lists the runner flavours a dispatched session may run on: the labels of each, its
capacity, and whether the triage may pick it. It is the only source of `runs-on` for the `agent`
job, so a payload, built by a triage or by hand, cannot start a runner outside it, such as a
GitHub-hosted one. Each flavour names its own label, because a job that asks for `self-hosted`
alone also fits an idle runner of another flavour. The capacity follows the runner configs of
`Jahia/github-actions-runners`. A new flavour is one entry, with `agentSelectable: false` until
the triage may pick it.

The session works in the repository that runs the workflow. It reads and reports on the thread
that `origin` names, which can be another repository of the same organization. The prompt is the
task of the session, and the thread is its context. A persona named in the prompt is a hint:
the session reads the whole thread and may choose another profile.

The payload, version 2. Only `origin` is required.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `version` | integer | `1` | Contract version. Another value fails the `plan` job. |
| `trigger` | `mention` or `review` | `mention` | The path that raised the request, which picks the job that runs: the agent session or the AI review. The validator still accepts `summary`, the retired TL;DR value, and such a payload runs nothing past `plan`. |
| `runner` | string | `default` | A flavour of [the runner list](#runner-flavours), whose labels become `runs-on` of the `agent` job. Any other value fails the `plan` job. `self-hosted` and the exact labels of a flavour, the older spellings, still resolve. |
| `timeout_minutes` | integer, 6 to 360 | `75` | `timeout-minutes` of the `agent` job. The agent stops 5 minutes before it, so the artifacts upload. |
| `model_complexity` | `simple`, `medium` or `complex` | none | The tier of the work, which the decision of the triage names. The agent job passes it to `ai-agent-setup`, whose `complexity` input it wins over, so the setup resolves the model from the table of the `AI_AGENT_MODELS` variable for the harness the session runs on. A payload that names no tier leaves the `complexity` input of the workflow to apply. |
| `origin.repository` | string `owner/repo` | none | Repository of the thread. It must belong to the owner of the running repository. |
| `origin.number` | integer | none | Issue or pull request number. |
| `origin.target` | `issue` or `pull_request` | `issue` | What the number names. |
| `session_index` | integer | `1` | Index of the session on the thread, shown in the prompt. |
| `guard_run_id` | integer | the running run | The run that took the lock and opened the session entry. Finalize closes that entry and releases that lock. |
| `cortex_ref` | string | `main` | Git ref of the cortex harness. |
| `claude_code_version` | string | `stable` | Claude Code version. |
| `reuse_claude_code` | boolean | `false` | Reuse a Claude Code binary already on the runner image (`reuse_installed_claude_code` of `ai-agent-setup`). |
| `skip_smoke_tests` | boolean | `false` | Skip the two model smoke tests of `ai-agent-setup`. |
| `debug` | boolean | `false` | Run the agent with debug detail. |

```json
{
  "version": 2,
  "runner": "small",
  "timeout_minutes": 30,
  "model_complexity": "medium",
  "origin": { "repository": "Jahia/sandbox", "number": 12, "target": "issue" },
  "session_index": 1,
  "guard_run_id": 1234567890
}
```

The workflow does not take the lock: the guard does, before the dispatch. Without `guard_run_id`, finalize closes a session entry of its own run and leaves a lock
of the guard in place, which the stale-lock rule reclaims. A payload that fails validation stops
at the `plan` job, before any agent starts, and also leaves the lock to that rule.

Two limits follow from that. A `timeout_minutes` above the `timeout_job` of the guard, plus its
10-minute margin, lets a fresh @-mention reclaim the lock as stale while the dispatched session
still runs, so the guard of the dispatching path must be given the timeout it dispatches. The
`plan` job refuses a pull request whose head lives in a fork, as the guard does, and the guard
stays the owner of every other eligibility rule.

## Triage and dispatch

Every admitted request runs through the triage: the `gate` job of `reusable-ai-request.yml`
decides WHETHER a session is owed, and the `triage` job decides HOW it runs and dispatches it.
That workflow runs no agent session itself — the session machinery lives in the execution
workflow alone.

```text
gate (check steps) ──► triage job on ai-triage ──► dispatched session (delivery-ai-agent.yml)
                           │
                           └─ cannot dispatch ──► the run fails; the thread hears, the retry handle stays
```

The `triage` job runs on the warm `ai-triage` runner, with the two model round trips of
`ai-agent-setup` skipped, because the triage call is itself the smoke test. The
`triage-dispatch` action then:

1. reads the thread and the mention from the event of the workflow, and writes the context file;
2. runs the triage session on the harness of the job, the `AI_AGENT_HARNESS` variable. On
   `claude-code`, it runs `jahia-ai-triage decide` in the cortex checkout, under the hard budget
   of the tool and a wall clock of 30 seconds more. On `vibe`, whose session the launcher of cortex
   does not start yet, it runs the same prompt of the skill through the `run.sh` of the harness,
   with Read and Skill alone, under the same budget, reads the reply as `decide` does, and
   validates the decision with `jahia-ai-triage check`. Either way, the job log follows the
   session live, then shows the payload and the prompt of the dispatched session;
3. turns the decision into the payload and the prompt of
   [a dispatched session](#dispatched-sessions): the persona as a hint, the brief, and the
   request verbatim;
4. validates that payload with the same code that the execution workflow runs, and dispatches it.

| Decision | Payload |
|---|---|
| `runner`, a flavour the triage may pick | `runner`; another name falls back to the defaults |
| `timeout_minutes` | `timeout_minutes`, never above `timeout_job` of the guard |
| `model_complexity` | `model_complexity` |
| `origin` | `origin` `{repository, number, target}` |
| `persona`, `prompt_brief` | the prompt, with the request after them |

The guard keeps the lock and the session entry. The dispatch sets `guard_run_id` to the run of the
guard, so the `finalize` of the dispatched run closes that entry and releases that lock. The
timeout never passes `timeout_job`, because the stale-lock rule reclaims a lock after that time
plus a margin, and it must not do so while the dispatched session still runs.

An LLM triage that goes wrong still costs no session, because the action falls back to a plain
dispatch; only a failure of the dispatch mechanism itself fails the request:

| Case | What runs |
|---|---|
| The triage declines, passes its budget, fails or answers an invalid decision | The dispatch, on the default parameters (`self-hosted`, `timeout_job`, the `model_complexity` input) and the request verbatim |
| The decision fails the validation of the execution workflow | The same default dispatch |
| The dispatch itself fails, or the execution workflow is absent from the repository | Nothing: the run fails, the failure aftermath posts on the thread, and the retry handle stays — a fresh mention, the pending review request |
| The `triage` job fails or never starts | The same: no session, a loud failure, a manual retry |

The output `dispatched` of the action says which case happened, and the job summary logs the
decision, the plan and the seconds the triage took, which is the dispatch log of each run. The
action sets `dispatched` right after the dispatch call succeeds, before anything that can still
fail, so a later error cannot start a second session.

The dispatch call sends `X-GitHub-Api-Version: 2026-03-10`. In that version of the REST API, the
call returns the run it started, so the outputs `run_id` and `run_url`, the `Dispatched` notice and
the job summary link the dispatched run. When the response does not carry the run, both outputs
stay empty and the dispatch still counts as done.

The first version dispatches in the repository of the thread. A decision may name another
execution repository, and the summary logs it, but nothing runs there until the commenter's write
access to it is checked.

## Captures in the task comment

The session stores its evidence, such as screenshots and videos, under `collected/` of the logs
directory. The task comment shows it, so a person never searches the artifacts:

- Three captures at most, one when it says it all, are attached to the task comment as soon as the
  agent has them, with `--attach` on the `jahia-issue-agent` command that writes the comment, and
  GitHub shows them inline.
- Any other relevant capture is a link, in a collapsed section. The caller uploads the logs
  directory to the Jahia QA server at `jahia_artifacts_url`, and the prompt gives the agent the
  address of a collected file there (`<jahia_artifacts_url>issue-agent-logs/collected/<path>`). The QA server is on the Jahia VPN,
  which GitHub cannot reach, so these stay links. Without `jahia_artifacts_url`, the comment names
  each file by its path ([`src/collect-note.mjs`](run/src/collect-note.mjs)).
- When the task comment is no longer the agent's newest comment, the agent posts it again with the
  files, and edits the old one to a one-line pointer without the marker. The progress sidecar then
  looks for the task comment again.

## Steering and STOP

A fresh comment mentioning the agent while a session runs is a **steering instruction**: the
running session polls for such comments between steps and once more before closing, reacts 👍
on each, reads the **entire comment** and does what it asks — redirect the work, take in new
input, or stop. There is no reserved keyword or comment format: a stop request in any phrasing
ends the session cleanly, with the closing task comment stating what was done and what
remains, and the logs artifact holding what the session collected. A stopped session is
recorded in the session table like any other.

A mid-run mention also reaches the guard, which finds the lock held and silently prevents a
second session — so the comment steers the running session and never starts, nor later
retriggers, another one. A session that never polls is bounded by its own wall clock and the
job timeout; those are the backstops, not a runner-side kill.

The wall clock of a session is `job_timeout_minutes` less a reserve of 5 minutes. The agent
knows it: just before the session starts, the run step adds a "Your time" section to the
prompt, with the clock time at which the run stops the agent. The section asks the agent to
close its task comment 10 minutes earlier, or a quarter of the wall clock below 20 minutes,
with what it found and the step that remains. An agent stopped before that close leaves the
thread with no answer.

A headless session ends at the first reply that calls no tool, even with work left. The prompt
says so, and on `vibe` the run also resumes such a session: when the CLI exits 0 with two
minutes of the wall clock left, and the task comment is missing or still at `🔧 Working`, the
`run.sh` of the harness resumes the same session with a short prompt to continue, at most three
times ([`src/task-state.mjs`](run/src/task-state.mjs) reads the state). After the session, the
run fails when the task comment is missing or still at `🔧 Working`, so the caller's failure
note tells the thread instead of a green job with a stale comment.

## Profiles and the write path

The session works as one of six SDLC profiles — Product Owner, Engineering Manager, Software
Developer, DevOps, QA, Security Engineer — picked by the model from the triggering comment
and the issue, and named in its opening task comment. The routing table and each profile's
skills live in the cortex `jahia-issue-agent` skill (`references/profiles.md`); the run
action only states the floor.

The permission surface is one list for all profiles, because the profile is only known once
the session runs. The runner is ephemeral, so local operations (file writes, read-only plain
git) are allowed generously; the `claude_code_disallowed_tools` default is the floor no
profile may cross — merge/ready/review, the raw `gh` issue writes (`gh issue create` and
`gh issue close` included),
arbitrary forge writes (`gh api`, releases, workflows, secrets), force/mirror/delete pushes,
`git remote`, and `EnterWorktree`, which would mint a worktree outside `cortex-sources` and
`cortex-worktree`. Which profile *uses* the write verbs is governed by the skill: only the
Software Developer ships code.

To reproduce a bug, or to capture screenshots and videos with Cypress, the agent starts a
local Jahia in Docker. The cortex `jahia-env` skill runs `cortex-lab` and `jahia-provisioning`,
and Cypress runs through `node`, `npm`, `npx` or `yarn`. All of these are allowed, with `docker`.
Around a Cypress run, the agent also needs `rm`, `sed` (an edit of a provisioning manifest),
`sleep`, `free`, `which` and `google-chrome --version`, which are allowed too.

`docker`, `node`, `npm`, `npx` and `yarn` run any code, and `GH_TOKEN` is in their environment.
For example, `docker run` can start an image that holds `gh`, and `node -e` can call the GitHub
API. The deny list matches the text of a command, so it refuses `gh api …`, but not
`node -e "…"` that calls the same API. For these five commands, the deny list stops only the
direct spellings. The real limit is the reach of the token, as for the issue writes below.
The token belongs to the agent account, whose GitHub rights are narrower than those of a team
member, and the runner holds no resource that could cause harm. The deny list stays as a guard on
the most harmful forge writes, not as a sandbox.

Each rule of the allow and deny lists that names a cortex command also has a twin on the old path
of the tool. For example, `gh-wrapper pr merge` has the twin
`tools/gh-wrapper/bin/gh-wrapper pr merge`.
The old path is the layout of a cortex older than `v0.9.0`, and of the `jahia-*` tools until they
move to the uv workspace. [`ai-agent-setup`](../ai-agent-setup) puts each command on the `PATH`.
`cortex-pr` has no twin, because no cortex has the path `tools/cortex-pr/bin/cortex-pr`.
The rules on `cortex-worktree` have no twin either: Cortex moves the verbs of a worktree from
`cortex-sources` to that tool, which has no old path. The rules on `acquire`, `current` and
`release` of `cortex-sources` go when that tool loses these verbs, as
[Jahia/cortex#994](https://github.com/Jahia/cortex/issues/994) states.

A person may ask the agent for a new issue, or for a place on a board. The agent runs `gh-wrapper issue create`, which keeps the duplicate check, then `gh-wrapper project item-add` and `project item-edit`. It never answers such a request with a draft for a person to paste.

The agent may also close its issue, through `gh-wrapper issue close` and as completed only, when
a person asked or when the finished work is linked and no step remains for anyone; the cortex
`jahia-issue-agent` skill states the rule, and a cortex `PreToolUse` hook refuses a close with no
`-c` closing comment. A close is reversible — `issue reopen` stays out of the allow list, so a
close a person undoes stays undone — and gh-wrapper publishes an `issue_closed` event for it.

An issue write runs through `gh-wrapper issue comment` and `gh-wrapper issue edit`, the
route the cortex `jahia-issue-agent` skill moves to, or through the issue-agent tool, which
stays allowed during that move. No rule binds these writes to the session's issue: the
token's reach bounds them, and the prompt holds the session to its issue. The guard writes
the overall-status comment with the agent account too, so it can be that account's last
comment: `--delete-last` is denied. The skill edits the task comment by its id, through the
`api` PATCH below, so an edit never reaches another comment of the account.

A pull request opens as a **draft**, and merging stays human-gated. Raw `gh pr create` stays
denied. The Cortex tool `jahia-pr` commits the changes of a worktree under a
Conventional-Commit title. Cortex renames that tool `cortex-pr`. The allow list carries both
names until the rename merges in Cortex and a later pull request removes `jahia-pr`, as
[#586](https://github.com/Jahia/jahia-modules-action/issues/586) states. The Cortex skill also
runs these writes itself, from the root of the Cortex checkout:

- `git -C sources/<name>@<slug> add <path>`, which stages a new file before `jahia-pr` commits
  it, because `jahia-pr submit` refuses an untracked file.
- `git -C sources/<name>@<slug> push -u origin <branch>`, never with force.
- `gh-wrapper pr create --draft`. The `PreToolUse` hooks of Cortex run in this session, as in
  any Cortex session, and one of them refuses a `gh-wrapper pr create` with no `--draft`.
- `gh-wrapper api --silent -X PATCH repos/<owner>/<repo>/issues/comments/<id> -F body=@<file>`.
  It edits the trail comment, the comment on a Cortex tracking issue that lists the pull
  requests of one piece of work, and the task comment of the session.

The session reads a worktree with `git -C sources/<name>@<slug> diff`, `show` and `status`.
Each read has two allow rules: the bare command, and the command with arguments. A rule with a
`*` in the path and a trailing ` *` does not match the bare command. The path stays relative
and unquoted, because the deny list refuses a quote in a `git -C` command. A range with `..` is
refused too, so the session reads its change with `diff --merge-base origin/<base>`.

A `*` in the middle of a permission rule stands for any text, spaces included. The allow rules
of the push, of the three reads and of the PATCH therefore take the values that vary. The same
`*` would also take a subcommand, an option or a refspec, so the deny list closes each such `*`:

- `git -C * -* push *` denies an option before `push`, such as `-c`, which makes git run a
  program.
- `git -C * * diff`, `git -C * * show` and `git -C * * status`, each in its bare form and with
  ` *`, deny any word between the path and a read. The `*` of the path would otherwise take a
  whole command, such as `push diff <branch>` or `remote add diff <url>`. `git -C * * add *`
  closes the staging write the same way.
- `git * --output*` denies the option that writes the output of a git command to a file at any
  path.
- `git -C * push * -*`, `git -C * push * +*` and `git -C * push *:**` deny an option, a forced
  refspec and a refspec with a colon after `push`, such as `--force` or `HEAD:main`.
- `gh-wrapper api * repos/* -* -*` denies a second option on the PATCH. `?`, `#` and `..` deny
  an endpoint that a query, a fragment or a parent segment moves.
- `..` is denied in a `git -C` command, where it moves the directory out of `sources/`.
- A quote, a backslash, `$` and a backtick are denied in a `git -C` command and in a
  `gh-wrapper api` command. No intended command holds them, and the shell turns them into an
  option that the rules above do not see, such as `'--force'` or `\-\-force`.

The method rules of `gh-wrapper api` (`-X POST`, `-X PUT`, `-X DELETE`, `--method`, `--input`,
`--field`, `--raw-field`) deny the usual spellings of another write. They are no complete
floor: a field with no `-X`, an attached `-XPOST`, a PATCH on another endpoint and a GraphQL
mutation meet no deny rule. The floor is that no allow rule of the session reaches them.

A rule never mixes a `*` with the trailing `:*` form. Claude Code then reads the whole rule as
a literal prefix, which matches only a literal `*`, so a rule that ends on a colon is written
`:**`. The `git -C * push:*` rules of earlier versions never matched for this reason. A rule
matches one backslash with four of them.

Iteration on an open pull request happens with the `git -C` push and with `gh-wrapper pr
edit`/`pr comment`; another person's branch is touched only when the triggering human asked
for it. Pushes authenticate as the agent account: the run action wires git to gh's
credential helper (`gh auth setup-git`) with the same `github_token` the session uses, the
chores token `AI_AGENT_GH_ISSUES_PRS_CHORES`.

Commits carry the identity of the agent account: `agent_login` as the name, and the
`git_user_email` input as the email. The run action imports the GPG key of the `gpg_key`
input. It sets `commit.gpgsign` and `user.signingkey` in the global git configuration,
because `cortex-sources` clones the repositories after that step. The same step unlocks the
key in `gpg-agent` for 24 hours. The session therefore signs with no passphrase, and its
environment never holds the passphrase. Any program that the session runs can still sign as
`jahia-ai` until the job ends. The key therefore belongs to `jahia-ai` alone, and never to
`jahia-ci`.

Per-profile model and runner defaults are not wired: `model_complexity` is a literal of
`reusable-ai-request.yml` and the runner is the triage's decision, while profile-based tuning
is a rollout (Phase 7) knob, not a dispatch-time decision — the profile is picked after the
runner exists.

## Credentials in the output of a tool

The session loads the `cortex-secret-mask` mod.
[`ai-agent-setup`](../ai-agent-setup#credentials-in-the-output-of-a-tool) states what the mask
covers and when a step warns.

The input `debug` writes the debug log of Claude Code to `session.debug.log` in the logs artifact.

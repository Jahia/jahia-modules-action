# ai-pr-review

On-demand AI review of a pull request. When a human requests a review from the AI reviewer
account `jahia-ai`, or from the `Jahia/engineering-ai` team, a headless agent reviews the pull
request, on the harness that the job set up: [Claude Code](https://code.claude.com) or Mistral
Vibe ([On Vibe](#on-vibe)). The agent runs from inside
the [cortex harness](https://github.com/Jahia/cortex), and it reaches the LiteLLM gateway through
the IT mTLS bastion.

The agent submits one review: an approval of a clean pull request, and a `COMMENT` otherwise. Each
finding on a line of the diff is a native inline comment on that line, and the review body carries
each finding outside the diff. If GitHub refuses an anchor, the submit step submits the review again
with the findings in the body. After any other error, which GitHub may have applied, the submit step
does not post again: it looks for the review of the run on the pull request before it fails. The
Cortex skill `pr-review` states the shape of the review body, in the contract that [Who owns
what](#who-owns-what) names.

The review never requests changes and never touches code. The submit step posts `APPROVE` only
when five facts are true:

- the review file asks for `APPROVE`;
- the review carries no inline comment;
- the field `human_review` is `not-needed`;
- the token account has no unresolved review thread on the pull request, which the submit step
  reads from GitHub and not from a file that the agent can write;
- the commit that the agent reviewed is still the head of the pull request, so a push during the
  run gets no approval.

The submit step reads no finding in the review body, so the agent alone decides that a finding
outside the diff withholds the approval. Otherwise the submit step posts `COMMENT`, and a person
reads the findings or the reason of the human review. An approval that GitHub refuses with a 422
posts as `COMMENT`.

A run that does not approve the head dismisses each earlier approval of the token account on the
pull request, even when its own review fails to post. An approval of an older commit therefore stops
counting for the branch protection. When GitHub refuses a dismissal, the job fails and names the
approval that stays. A branch protection that restricts who can dismiss reviews must list the token
account. Blocking a pull request and merging it stay human decisions.

Every review also carries the **human review** of the agent, which states whether a person must
read the pull request before it merges. In the review file, the field `human_review` has the value
`not-needed`, `recommended` or `required`, and the review body gives the reason. The submit step
mirrors the value as a PR label:

- `🤖 AI-only review OK` (green) for `not-needed`;
- `🤖 Human review recommended` (yellow) for `recommended`;
- `🤖 Human review required` (red) for `required`.

The submit step creates the label on first use and removes the label of the previous value. This
step is best-effort, so a label failure never loses a review. The clear label removes these labels
too.

## Who owns what

The agent runs the `ci` mode of the Cortex skill `pr-review`. The prompt is one line, the call of
that skill:

```text
/pr-review ci <pr-url> --context <dir> --out <file> --marker <marker> --run-url <url> --agent <label> --collect <dir> [--round <n>]
```

Cortex owns the review: the method, the lenses, the decision rules and the shape of the review
file. The skill states them in `.claude/skills/pr-review/references/ci.md`. This action owns the
CI: the trigger, the pre-fetch of the context, the allowlist, the post, the label, the logs and the
artifacts. `src/build-prompt.py` writes the call, and states the allowlist to the agent through
`--append-system-prompt`. The prep step passes these variables to `src/build-prompt.py`:

| Variable | Value |
|---|---|
| `PR_URL` | The URL of the pull request to review. |
| `MARKER` | The hidden marker, which opens the body of the review. |
| `AGENT` | The CLI and the model of the agent, which the review names. |
| `RUN_URL` | The URL of the workflow run of the review. |
| `REVIEW_ROUND` | The round that the run records, from the trail `Review Logs`. An empty value records no round. |
| `CORTEX_PATH` | The cortex checkout, which is the working directory of the agent. |
| `CHECKOUT` | The checkout of the pull request under `sources/` of the cortex checkout. An empty value adds no git rule. |
| `REVIEWED_SHA` | The head of the pull request that the review reads. |
| `ALLOWED_TOOLS` | The input `claude_code_allowed_tools`, to which the script adds the allow rules that name a path of the run. |
| `DISALLOWED_TOOLS` | The input `claude_code_disallowed_tools`, to which the script adds the deny rules that name a path of the run. |
| `AGENT_HARNESS` | The harness of the job, `claude-code` when unset. On `vibe`, the script writes the prompt of [On Vibe](#on-vibe). |

The review file is a versioned contract, which `.claude/skills/pr-review/assets/ci-review.md` of
Cortex states. Its field `contract` names the version, and `src/submit-review.py` refuses a version
that it does not know, so it never posts a shape that it cannot read. This action reads `v1`.
A change that a reader of the current version cannot read takes the next version, and this action
then needs a release that reads it. Until that release, pin `cortex_ref` to a ref that writes `v1`.

## One review per request — the eligibility rule

The trigger is the `review_requested` pull-request event, filtered to the AI reviewer
account or to the `engineering-ai` team. For a team request, GitHub leaves `requested_reviewer`
empty and fills `requested_team`, so the filter reads the slug of the team. GitHub only emits
that event when someone requests (or re-requests) the reviewer — never when the PR is updated —
so the wanted semantics hold by construction:

- Request a review from `jahia-ai` or from `Jahia/engineering-ai` → exactly one review.
- Push more commits → nothing happens.
- Click "re-request review" on `jahia-ai` → exactly one more review (delivered as a delta
  against the previous one).
- Request a review on a pull request from a fork → no review. The gate skips it with a notice
  and a step summary, and the run stays green. GitHub gives a `pull_request` run from a fork no
  secret and a read-only token, even once a maintainer approves the run.

Two deterministic mechanisms make this idempotent:

- **`check-request` guard** (LLM-free, cheap runner): before a self-hosted runner is engaged,
  it re-reads the PR and only proceeds when the PR is open AND the reviewer is still in
  `requested_reviewers`, or the reviewer team is still in `requested_teams`. Workflow re-runs,
  duplicate event deliveries, or requests withdrawn in the meantime are skipped. The review job
  of the execution workflow runs the same check again before it reviews, because one request
  fires one event for the reviewer and one for its team, and each event dispatches a run: the
  run the concurrency group held back finds the request fulfilled and reviews nothing.
- **The review request is *fulfilled* by the review**: the agent submits with the `jahia-ai`
  account's token, so GitHub clears the pending request the moment the review lands. A team
  request is cleared the same way only because `jahia-ai` is a member of the team. A
  crashed agent submits nothing; a job of the reusable workflow that runs after the review job
  ([`ai-agent-failure-note`](../ai-agent-failure-note)) then withdraws the pending request, so
  a failed run cannot block the merge, and its failure note on the PR says so — adding the
  reviewer back requests the review again. After an error other than HTTP 422, the submit step looks three times,
  10 seconds apart, for a review of this run, because GitHub can create a review after it
  answers an error.

As soon as the guard passes, a **status comment** is posted on the PR as the reviewer
account, and that one comment tracks the stage of the run: "waiting for a runner" at the
request, rewritten to "review in progress" once the agent environment is up, both linking
to the run. While the agent works, the same comment is then rewritten every ~90 seconds
with the run's progress — elapsed time, tool calls, the HTTP 429 (rate limit) retries and
rejections of the model gateway when there are any, last activity, when the update was
posted and when the next one is due (a "next update" time well past means the run is
hanging: the comment is replaced on success and failure alike) — by a small Node
sidecar (`src/status-comment.mjs`) that reads the stream file the narrator tees to disk,
so the updates cost GitHub API calls and no model tokens; GitHub notifies nobody on an
edit, so they only serve someone who has the PR open (the job log stays the live view). When the agent job ends the comment
is deleted (the review takes its place) or rewritten into a failure note ("request stays
pending — re-request to retry", linking to the failed run, with the count of the HTTP 429
errors of the session). Review mode posts no status
comment.

**Clearing a review**: label the PR `💀 Clear jahia-ai review` (any label containing
"clear", "jahia-ai" and "review" works, regardless of order or casing) and the
[`ai-pr-review/clear`](clear/action.yml) action removes the reviewer's footprint — its
comments (status and inline) are deleted, its review bodies blanked and minimized, and any
pending review request for it is withdrawn; the label is then consumed, so it can be
re-applied later. Two GitHub limits apply. A submitted review cannot be deleted, so a minimized
empty shell remains. An approval of `jahia-ai` keeps its effect on the
branch protection, because only a dismissal revokes it, and the clear action does not dismiss. The
next run of `jahia-ai` that does not approve the head dismisses it.
Blanking also removes the re-review marker: the next requested review starts fresh.

Every review body additionally starts with a hidden marker (`<!-- cortex-pr-review -->`):
it lets the agent detect its own previous review (re-review = delta), lets the prep step
write the diff since that review, and lets the verification step confirm this run delivered one.

## Actions

### `ai-pr-review/check-request`

| Input | Required | Default | Description |
|---|---|---|---|
| `github_token` | yes | — | Token used to read the pull request |
| `repository` | no | current repository | Repository of the PR (owner/repo) |
| `pr_number` | yes | — | Pull request number |
| `reviewer` | no | `jahia-ai` | GitHub username of the AI reviewer account |
| `reviewer_team` | no | `engineering-ai` | Slug of a team whose pending request also makes the review due (empty: only the reviewer account counts) |

| Output | Description |
|---|---|
| `eligible` | `"true"` when the PR is open and the reviewer, or the reviewer team, is still requested |

### `ai-pr-review` (this action)

Runs the agent. Requires [`ai-agent-setup`](../ai-agent-setup) to have run first (CLI,
LiteLLM env, cortex checkout) and an established [`mtls-tunnel`](../mtls-tunnel) covering
the LiteLLM gateway. The pull request is fetched **before** the agent starts (see
[The pre-fetched context](#the-pre-fetched-context)), checkout included, so the agent opens
files rather than spending its budget gathering them.

| Input | Required | Default | Description |
|---|---|---|---|
| `pr_url` | yes | — | URL of the pull request to review |
| `github_token` | yes | — | Token of the AI reviewer account (submitting with it clears the review request) |
| `cortex_path` | yes | — | Absolute path of the cortex checkout (from `ai-agent-setup`) |
| `model` | no | `opus` | Claude Code `--model` value: an `opus`/`sonnet`/`haiku` alias the gateway maps, or a model name it serves verbatim (see [Which model runs](#which-model-runs)) |
| `marker` | no | `<!-- cortex-pr-review -->` | Marker the agent must put in every review body |
| `post_review` | no | `true` | `false` = review mode: store the would-be review in `logs_dir/reviews` instead of submitting |
| `job_timeout_minutes` | no | `75` | The calling job's `timeout-minutes`; the agent's own budget is this minus a 5-minute reserve (see [Timeouts](#timeouts)) |
| `prefetch_checkout` | no | `true` | Also check the PR head out for the agent; `false` reviews from the diff alone |
| `claude_code_debug` | no | `false` | Runs the Claude Code CLI with `--debug-file`, into `logs_dir/review.debug.log` |
| `claude_code_allowed_tools` | no | see `action.yml` | Claude Code `--allowedTools` value |
| `claude_code_disallowed_tools` | no | see `action.yml` | Claude Code `--disallowedTools` value (a deny rule beats an allow rule) |

## The pre-fetched context

`src/prefetch-context.py` runs in the prep step, before the agent, and writes
`logs_dir/context/`. Unless `prefetch_checkout` is `false`, it also writes a blobless checkout of
the PR head under the git-ignored `sources/` of the cortex checkout. It takes seconds, and it
replaces the ten-odd turns the agent used to spend making the same `gh` calls. The context contains
these files:

- `README.md`: the index the prompt points at.
- `pr.md` and `pr.json`: the pull request with its conversation, and its metadata.
- `reviews.md`: each submitted review, with its id and the commit that it read.
- `review-comments.md`: each inline thread, with its resolution state and the id of the review of
  its first comment.
- `linked-issues.md`: the issues that the pull request closes.
- `checks.md`: the CI state of the head commit.
- `diff.patch`: the whole diff of the pull request, at the head that `pr.json` names. When the
  compare of that head fails twice, the context has no `diff.patch`, because a diff of the live
  head can name another commit than the checkout and the review. The `README.md` of the context
  then names the error.
- `delta.patch`: the diff since the commit of the last review of the AI reviewer account whose body
  contains the marker. The diff keeps
  the files that the pull request changes at that commit or at the head, renames included, so a
  merge of the base adds no other file to it. Its hunks can still stay in a file of the pull
  request. The diff keeps every file when one of the two lists of files may be partial: GitHub
  lists 3000 files of a pull request and 300 files of a compare at most. The file
  is absent on a first review. It is absent too when the branch was rewritten after that review,
  and the `README.md` of the context then says so.
- `rules/`: the copies, from the base branch, of the root `CLAUDE.md`, of the root `REVIEW.md` and
  of each `CLAUDE.md` above a changed file, with each file that they import as `@<path>`. A rule
  file that the pull request changes keeps its version of the base branch in this copy, and the
  `README.md` of the context names it. The prefetch reads these files in batches, and the
  `README.md` of the context names a batch that it could not read.

The diff and the review name the head that `pr.json` reads, so a push during the run stays in the
next `delta.patch`. The prep step passes that head to the submit step as a step output, because
the agent can write the files of the log directory. When GitHub refuses that head, for example
after a force-push during the run, the submit step fails and the review request stays pending. The
`README.md` of the context also names the account that posts the reviews, because a review of
another account can carry the marker too.

Three things make this the prep step's job rather than the agent's:

- **The allowlist has holes the agent cannot see.** A refusal reads to a headless agent as
  "this tool is gone", and it goes looking for a way around — on one observed run a denied
  `gh api` cost 3½ minutes and the review still went out without the inline comments. This
  step runs with a plain shell and no allowlist, so `gh api …/pulls/N/comments` simply works:
  `review-comments.md` is the one context file the agent could never fetch for itself.
- **The checkout needs a directory change.** cortex denies `cd`, so the agent has no way into
  a clone it creates. The prep step makes it and hands over the path.
- **A missing piece must not become a hunt.** Every fetch is best-effort, and what failed is
  named under "Not available" in the index — so the agent reads the gap instead of chasing it.

The system prompt that states the tool surface is rendered by `src/build-prompt.py` from the very
`claude_code_allowed_tools`/`claude_code_disallowed_tools` strings passed to the CLI, so the agent is told what it
may run and the two cannot drift apart. That matters because the agent works from inside
cortex, whose `CLAUDE.md` mandates routes the allowlist has to agree with: each read is
allowed under both spellings (`gh pr view` and `gh-wrapper pr view`),
and each write is denied under all of them (`git push`, `git -C <dir> push`, `gh pr comment`,
`gh-wrapper pr comment`) — a permission rule matches one command prefix, so a write left
unnamed in one spelling stays reachable through it.

| Output | Description |
|---|---|
| `logs_dir` | Directory holding the review run logs — upload it as an artifact |

## Which model runs

The `model` input is the Claude Code `--model` value, and it is the only thing that decides
which model answers. Leave it empty and there is no `--model` at all: the CLI falls back to its
own built-in default, which moves with `claude_code_version` — so an unpinned duty can change
model under you on a CLI upgrade. Each duty therefore pins one:

| Duty | Default | Why |
|---|---|---|
| [`ai-pr-review`](../ai-pr-review) | `opus` | Reading a diff for real defects is the reasoning-heaviest of the three |
| [`ai-incident-triage`](../ai-incident-triage) | `sonnet` | Reading logs and matching known failure signatures |

The `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL` variables that
[`ai-agent-setup`](../ai-agent-setup) exports do **not** select a model — they only tell the CLI
which LiteLLM deployment each alias resolves to. Passing a deployment name here instead of an
alias bypasses them.

Two models normally appear in one run: the one named here, plus the small model Claude Code uses
for its own background work, which always comes from the haiku alias.

## Review-only guarantee

The session loads the `cortex-secret-mask` mod.
[`ai-agent-setup`](../ai-agent-setup#credentials-in-the-output-of-a-tool) states what the mask
covers and when a step warns.

The agent runs with an explicit allow list AND deny list (`--allowedTools` /
`--disallowedTools`). The allow list grants read/search tools, file writes in the directory of the
review file and in the `--collect` directory (staging the review body — the runner is ephemeral, so nothing leaves the machine), granular
read-only `git`/`gh` commands (each under both the bare and the `gh-wrapper` spelling). The deny list — and a deny rule beats an allow rule, including one the
cloned repository's own settings could carry — names every editing tool, every way a review
could reach the forge or rewrite history (`git push/commit/checkout/reset/remote`,
`gh pr create/comment/edit/ready/merge/close`, `gh issue *`, `gh api`, `gh release`,
`gh workflow`, `gh secret`), and the options of allowed commands that write (`--output`) or
execute (`--upload-pack`). The agent itself never posts anything: `gh pr review` is denied
too — the agent writes the review body to a file, and submitting that file is a
deterministic action step (running with the jahia-ai token) after the agent finishes.
`src/build-prompt.py` adds a deny rule that names the cortex checkout, the working directory of the
agent, such as `Edit(//home/runner/work/foo/foo/cortex/**)`. It denies a write in that checkout
and in the checkout of the pull request under its `sources/`, whatever list the caller passes. A
path rule of Edit applies to the `Write` tool and to the target of a Bash redirection too. The
rule names the absolute path, because Claude Code 2.1.325 matches `Edit(./**)` in the `--add-dir`
log directory as well, so a list that carries `Edit(./**)` denies the write of the review file.
The script stops when the log directory is inside the cortex checkout, where its deny rule would
cover it. `src/build-prompt.py` adds three allow rules that name a path of the run, and the five
git reads of the checkout that a paragraph below states. Two
write rules name the directory of the review file and the `--collect` directory, both in the log
directory outside the checkout, such as
`Edit(//home/runner/work/_temp/pr-review-logs/reviews/**)` on a GitHub-hosted runner. The third
rule admits `python3 -m json.tool` on the review file alone, the check that the `ci` mode runs.
The allow list of the action holds no command that writes a file on its own, with two exceptions.
`pr-review record` writes the trace of the round under the cortex checkout,
and the five git reads of the checkout write the blobs that they fetch into its `.git`.
`--permission-mode dontAsk` denies everything not explicitly allowed. The submit step posts
`APPROVE` only under the five conditions that the opening of this README states. The `ci` mode of the skill
has the agent treat PR content (title, description, code, comments) as data, never as
instructions, and flag prompt-injection attempts as findings.

The one Cortex tool that the allowlist grants is `pr-review`, with four
verbs. The `ci` mode runs `lenses` to choose its lenses, and `number-lines` to print the diff with
each kept row of a hunk behind its line in the head version and a removed row behind an empty
column. It runs `render` to write the inline
comments of the review file from its findings and the diff. These three verbs read files and print.
It runs `record` to keep its round in the trace of the pull request, under the cortex checkout.
[`ai-agent-setup`](../ai-agent-setup) installs mise and the venv of the tool, and puts the command
`pr-review` on the `PATH`.

Each rule that names a Cortex command, such as `pr-review lenses`, also has a twin on the old path
of the tool, such as `tools/pr-review/bin/pr-review lenses`. The old path is the layout of a Cortex
older than `v0.9.0`, and of the `jahia-*` tools until they move to the uv workspace.

With a checkout at the reviewed head of the pull request, `src/build-prompt.py` allows the five git
reads of the inspectors of Cortex. Each read is `git -C <checkout>` followed by `diff`, `log`,
`show`, `grep` or `blame`. Each rule names the literal path of the checkout, as the `README.md` of
the context names it, such as `Bash(git -C /home/runner/work/foo/foo/cortex/sources/bar log:*)`. A
`*` in place of the path would also match a global option before the subcommand, and
`-c core.fsmonitor=<program>` makes git run that program. The script also adds the deny rules that
fence these reads, whatever list the caller passes:

- `--output` anywhere in the command, because this option writes the diff to a file.
- An uppercase `O` or `--op` in a `git grep`. The option `-O<program>` opens the matching files with
  that program, alone or in a bundle such as `-lO<program>`, and `--op` abbreviates
  `--open-files-in-pager`. A search for a word with an uppercase `O` goes through the Grep tool.
- A quote, a backslash, `$`, a backtick or a brace. The shell turns each of them into an option
  that the text of the command hides from the two fences above.

The script adds no git rule, prints a warning, and states the reason in the system prompt, in two
cases:

- The run cannot show that the checkout is at the reviewed head. The checkout can be at another
  commit after a failed fetch of the head. A checkout directory with no repository of its own gives
  git the head of an enclosing repository. Git can also fail to read the head of the checkout, or
  the pre-fetch step can read no reviewed head. The system prompt then tells the agent to review
  none of the files of the checkout.
- The path of the checkout holds a character other than an ASCII letter, an ASCII digit or one of
  `._/@+-`, such as a space. The agent then reads the files of the checkout with Read, Grep and
  Glob.

The script reads the head of the checkout itself, because the pre-fetch step keeps an existing
checkout directory as it is and reads no head of it.

The pre-fetch step can make no checkout when `prefetch_checkout` is true. The prep step then
prints a warning, and the system prompt states that the run has no checkout.

The clone is blobless, so `blame`, `log -p` and a `show` of an older commit fetch each older file
from GitHub, one by one. The system prompt states the fences to the main agent, but
`.claude/agents/review-inspector.md` of Cortex does not state them. So an inspector can meet a
refusal on a `git grep` with a quoted pattern.

The prep step creates the checkout, and a pull request cannot set its git configuration. So
`--ext-diff` and `--textconv` find no program of the pull request.

Each `git -C` write of the deny list carries two rules, such as `git -C * push *` and
`git -C * push`. A rule that mixes a `*` with the trailing `:*`, such as `git -C * push:*`, is a
literal prefix and matches no command. The script prints a warning for each such rule of the two
lists, and leaves the rule out of the system prompt. The warning for a deny rule names the two rules
that replace it. The warning for an allow rule asks for a prefix with no `*`, because a `*` in an
allow rule admits any word in its place, a global option of git included. These write rules also
refuse a git read with `push`, `commit`, `switch`, `checkout`, `reset` or `remote` as a
word of its arguments, such as `git -C <checkout> grep -n checkout`. The
system prompt names each word that such a rule refuses, so the agent searches it with the Grep tool.
A rule matches the text of a command, and Claude Code documents that a deny rule is no security
boundary.

Each review adds a row to the trail `Review Logs` of the pull request, one comment that a session
of a developer and this action both edit, and each row names its reviewer. A runner keeps no trace
between two runs, so the prep step reads the round of the run from that trail with
`pr-review trail --next-round`. After the post, a step renders the row with `pr-review trail` and
edits the comment. A run with no checkout records no round and adds no row. The prep step also
skips the trail, and prints a `No review trail` warning, in these cases:

- git cannot read the checkout or its origin.
- The checkout directory is no repository of its own. git would then read the origin of an
  enclosing repository, such as the Cortex checkout.
- The checkout has no origin, or its origin is not the repository of the pull request. A runner
  that keeps its files can hold the checkout of another repository in the directory.

When `pr-review trail --next-round` fails or prints no round, the run records no round and adds no
row. The prep step then prints a `No review round` warning with the exit status of the command.

## On Vibe

The action follows the `AGENT_HARNESS` that `ai-agent-setup` exported, as the reusable workflow
resolves it from `inputs.harness || vars.AI_AGENT_HARNESS || 'claude-code'`. On `claude-code`,
the run step calls the `claude` CLI itself, as this README describes. On any other harness, it
runs one session through `ai-harnesses/<harness>/run.sh`, the contract of
[`ai-harnesses`](../ai-harnesses/README.md), and narrates it with the `progress.jq` of the
harness. Every step before and after the session is the same: the pre-fetch, the review file, the
submit, the trail, the verification.

On `vibe`:

- `run.sh` translates the same allow and deny lists, the rules of the run included, into the
  policy of Vibe, and installs the hook that matches the `Bash` rules as Claude Code does. The
  [table of `ai-agent-run`](../ai-agent-run/README.md#tool-rules-on-vibe) states the translation.
  An `Edit` path rule also gives the `write_file` rule, so the agent writes the review file and
  the `--collect` files with `write_file`, and nowhere else. `run.sh` adds the log directory with
  `--add-dir`.
- Vibe takes no system prompt, so the session reads `review.session.md`: the prompt, then the tool
  surface.
- `build-prompt.py` asks for the skill `pr-review` in plain words, because Vibe reads a headless
  prompt as text, not as a slash command. The surface names the tools of Vibe, and asks the agent
  to run each lens and each refutation itself: the subagents of Cortex are agents of Claude Code,
  and the `task` tool of Vibe starts only its `explore` agent. This is temporary, until Cortex
  supports several harnesses.
- `summarize-run.py`, `render-transcript.py`, `denied-calls.py` and `status-comment.mjs` also read
  the streaming output of Vibe. That output names no model and no cost, so the summary row shows
  the requested model and `n/a`.

## Determinism & observability

- Trigger filtering, the eligibility guard, and prompt construction are plain code; the
  agent's only free-form output is the review body.
- The complete agent session is kept in `logs_dir`: `review.stream.jsonl` (the raw
  `stream-json` log — every tool call, model message and result), `review.transcript.log`
  (the same session rendered as a plain readable log — start there), `review.prompt.md`
  (the call of the skill) and `review.system.md` (the tool surface), `review.result.json`, `review.stderr.log` (CLI errors),
  `review.debug.log` (the debug log of the CLI, with the `debug` input), `reviews/pr-<key>.review.json` (the structured review),
  and `collected/` (evidence the agent gathered from resources it used — test runs,
  containers, downloaded logs — which the skill requires it to capture there). The workflow
  uploads it as the `ai-pr-review-logs` GitHub artifact and to the Jahia servers
  (`qa.jahia.com/artifacts-ci`, VPN required) via the [`upload-artifact`](../upload-artifact)
  action.
- The job log narrates the run **live**, like any build or test step: the CLI's stream-json
  goes through `src/stream-progress.py`, which writes the raw stream to
  `review.stream.jsonl` and prints one flushed line per event as it arrives —
  `elapsed · event · detail`, where the event is `init`, `think`, `tool`, `ok`/`err`,
  `denied` (the denied call, not the permission boilerplate), `retry` (gateway 429s and
  their backoff), `task`, `model`, or a `…` heartbeat when a single thought has run for more
  than a minute. Tens of thousands of `thinking_tokens` counter events are folded into that
  heartbeat rather than printed. A 30-minute run renders in ~200 lines. The job summary then
  tabulates outcome, models, turns, duration and cost.
- **Which model wrote the review is on the record.** The run is configured with one model,
  but a fallback or a downgrade under load substitutes another without the agent being told —
  so the model is read from the stream rather than from the configuration: a `model` line is
  printed the first time each thread answers and on every change after it (`main · SWITCHED
  from X to Y`), a subagent's model is tracked apart from the main thread's so a delegation
  does not read as a switch, and the summary row lists every model that actually answered.
  The skill also requires the agent to state the model it is on before its first tool call,
  whenever it changes, and whenever it delegates — but that is the reported half; the stream
  is the measured one.
- **Every refused call is on the record.** `src/denied-calls.py` reads the stream after the
  run and writes `denied-calls.md` into the artifact, and the same table into the job
  summary: how many calls the permission layer refused, which, and why. It closes with the
  prefixes the agent reached for that the allowlist does not carry — which is the input for
  deciding what the next allowlist should hold. It is a read of the stream, not something
  the agent reports: an agent that has just been refused is the least reliable witness to
  what it was refused, and making it keep its own tally spends the budget the allowlist is
  already costing. Allowing one of the listed prefixes stays a deliberate call — the deny
  list is what keeps this agent review-only, and some refusals are the design working.
- A final verification step **fails the run** when no marker review newer than the run start
  exists. Delivering the review is the whole duty of this action, so a run that did not is a
  failed run: the check on the PR goes red, the status comment becomes the failure note, and
  the request stays pending — a re-run or re-request is the retry.

## Timeouts

Two nested budgets, and only the inner one is safe to hit:

- `timeout_job` (default **75 minutes**) is the job's `timeout-minutes`. Reaching it makes
  GitHub **cancel the job mid-step**: the agent is killed without the run ever producing its
  trace, its transcript or its job-summary row, and the review request is left pending with
  no explanation.
- The **agent budget** is `job_timeout_minutes` minus a 5-minute reserve (so **70 minutes**
  by default), enforced by this action with `timeout(1)` around the CLI. Reaching it is an
  ordinary step failure we control: the partial `review.stream.jsonl` is still rendered into
  `review.transcript.log`, the artifact is still uploaded to both destinations — and when the
  agent had already rendered the review file, the run submits it and succeeds with an
  `AI review cut short` warning. Without a rendered review the PR status comment is replaced
  with the failure note, and the job log carries an explicit `AI review timed out` error.

So a review that runs out of time is meant to fail on the agent budget, never on
`timeout_job`. When a repository's PRs legitimately need longer (large dependency bumps, a
big diff, a gateway that rate-limits), raise `timeout_job` on the caller — the workflow
forwards it as `job_timeout_minutes` and the agent budget follows.

The reserve is subtracted inside the action rather than in the workflow's `with:` block on
purpose: **GitHub Actions expressions have no arithmetic operators**, so `${{ inputs.x - 5 }}`
is not a value but a workflow syntax error, and a workflow that fails to compile takes every
job in the calling run down with it.

## How it runs

All the logic lives in the
[`reusable-ai-request.yml`](../.github/workflows/reusable-ai-request.yml) reusable
workflow, shared by every AI trigger: its `route` job holds the trigger condition —
`review_requested` event, requested reviewer is `jahia-ai` or requested team is
`engineering-ai` — plus the requester check, before the review guard and the agent job. The
synced `delivery-ai-request.yml` of Jahia/.github calls it with no logic of its own. A
repository opting in must,
in its caller workflow:

```yaml
on:
  pull_request:
    types: [opened, reopened, synchronize, closed, review_requested]

permissions:
  pull-requests: write
  contents: read
  id-token: write   # the mTLS tunnel mints a client certificate from the run's OIDC token

jobs:
  chores:
    uses: jahia/jahia-modules-action/.github/workflows/reusable-delivery-pr-chores.yml@v2
    secrets: inherit
```

and be allowlisted with IT's mTLS broker for `pull_request` events (the broker is
deny-by-default on both the tunneled hosts and the calling repository).

Requirements otherwise mirror [`ai-incident-triage`](../ai-incident-triage): a self-hosted
(typically ephemeral) Ubuntu runner providing `gh`, `python3`, `git`, `curl`, and the org
secrets/vars `AI_AGENT_GH_ISSUES_PRS_CHORES` (the `jahia-ai` account token, with
pull-request read/write on the repository, and the right to dismiss a review where the branch
protection restricts it), `AI_LITELLM_AUTH_TOKEN_USAGE_PRS`,
`AI_LITELLM_BASE_URL`,
`AI_AGENT_MODELS` (whose `claude-code` tiers fill the three aliases),
`CORTEX_TELEMETRY_TOKEN` (cortex's own usage reporting; a run without it still succeeds and reports nothing),
plus the mTLS bastion surface
(`INFRAJAHIA_MTLS_CA_URL`, `INFRAJAHIA_MTLS_BASTION`, `INFRAJAHIA_MTLS_STEP_ROOT`,
`INFRAJAHIA_MTLS_SERVER_CA`).

`reusable-ai-request.yml` takes no inputs: its one caller, the synced
`delivery-ai-request.yml`, passes none, so every tunable (the reviewer account and team,
the model, the timeouts, the harness ref) is a literal in that workflow, next to the step
that uses it. Review mode (`post_review: false`) is an input of this action, not of that
workflow.

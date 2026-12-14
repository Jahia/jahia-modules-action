# ai-agent-failure-note

Writes the failure of an AI job on the comment that follows its work, with the count of the
HTTP 429 (rate limit) errors of its session. The workflow
[`reusable-ai-agent-execution.yml`](../.github/workflows/reusable-ai-agent-execution.yml) runs it
in a job that needs the AI job, with `always()`. That job still runs when the AI job hit its
timeout, lost its runner or was cancelled, while none of the steps of the AI job do.

## What it does

1. Downloads the logs artifact of the session (`ai-pr-review-logs` or `ai-issue-agent-logs`),
   and the `ai-agent-setup-logs` artifact that the job uploads when
   [`ai-agent-setup`](../ai-agent-setup) fails, before the agent starts. With neither, the note
   says that the errors could not be counted.
2. Counts the HTTP 429 answers of the model gateway in each `*.stream.jsonl` file: a
   `system/api_retry` event with `error_status` 429 for each retry, and a synthetic assistant
   message for each request rejected after all its retries. A rejection in a subagent ends that
   subagent, so the rejections of subagents are counted apart. A setup check whose result
   carries `api_error_status` 429 counts as a rejection at the setup checks. The note quotes the
   message of the last rejection, where the gateway says why it refused, such as a usage limit
   and the time it ends.
3. Writes the note:
   - `kind: review` withdraws the review request of the agent and of `reviewer_team`, because a
     pending request can block the merge. It then rewrites the sticky status comment of
     [`ai-pr-review`](../ai-pr-review), and creates the comment when it is gone.
   - `kind: session` replaces the progress lines of the task comment of the issue agent of this
     run, and keeps the work and the footer of the agent. With no task comment, the agent died
     before it wrote one, and the note is a new comment.

`src/rate-limits.mjs` holds the counter. The progress sidecars of `ai-pr-review` and
`ai-issue-agent/run` import it, so the progress lines of a running session and the failure note
give the same numbers.

## Usage

```yaml
review-failed:
  needs: [plan, review]
  if: always() && (needs.review.result == 'failure' || needs.review.result == 'cancelled')
  runs-on: [self-hosted, slim]
  steps:
    - uses: jahia/jahia-modules-action/ai-agent-failure-note@v2
      with:
        kind: review
        github_token: ${{ secrets.AI_AGENT_GH_ISSUES_PRS_CHORES }}
        repository: ${{ github.repository }}
        number: ${{ needs.plan.outputs.origin_number }}
        job_result: ${{ needs.review.result }}
        logs_artifact: ai-pr-review-logs
```

`action.yml` describes every input.

## Tests

```bash
node --test ai-agent-failure-note/tests/*.test.mjs
```

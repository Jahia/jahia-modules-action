// Write the failure of an AI job on the comment that follows its work, from a job that runs
// after it. A job that runs after it still writes when the AI job hit its timeout or lost its
// runner, which no step of the AI job survives. The note counts the HTTP 429 answers of the
// model gateway, read from the stream file of the logs artifact, and from the results of the
// setup checks of ai-agent-setup when the job failed before the agent started.
//
// Two kinds of comment:
// - review: the sticky status comment of ai-pr-review, found by its marker, and created when
//   it is gone.
// - session: the task comment of the issue agent, found by the marker bound to the run id. The
//   note replaces the progress lines of the sidecar, so the work the agent wrote stays. With no
//   task comment, the agent died before it wrote one, and the note is a new comment with a
//   marker of its own, so a re-run of the agent never takes it for its task comment.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

import { withProgress } from '../../ai-issue-agent/run/src/progress-body.mjs'
import { addTallies, formatRateLimits, tallySetupResult, tallyStream } from './rate-limits.mjs'

// The files ai-agent-setup writes in its logs folder, one result for each setup check.
const SETUP_RESULTS = new Set(['smoke.result.json', 'cortex-check.result.json'])

// Each artifact is downloaded in a folder of its name under `dir`. The tally of its stream files
// and setup results, with the names of the artifacts that hold one, or null with none.
export function tallyLogs(dir) {
  const setup = []
  const streams = []
  const artifacts = new Set()
  const walk = (path, artifact) => {
    let entries
    try { entries = readdirSync(path) } catch { return }
    for (const name of entries) {
      const child = join(path, name)
      if (statSync(child).isDirectory()) walk(child, artifact ?? name)
      else if (name.endsWith('.stream.jsonl')) { streams.push(child); artifacts.add(artifact) }
      else if (SETUP_RESULTS.has(name)) { setup.push(child); artifacts.add(artifact) }
    }
  }
  if (dir) walk(dir, null)
  if (!setup.length && !streams.length) return null
  // The setup ran first, so the message of a later rejection in the session wins.
  const tally = addTallies([
    ...setup.map((file) => tallySetupResult(readFileSync(file, 'utf-8'))),
    ...streams.map((file) => tallyStream(readFileSync(file, 'utf-8'))),
  ])
  return { tally, artifacts: [...artifacts].filter(Boolean).sort() }
}

const OUTCOMES = { failure: 'failed', cancelled: 'was cancelled or timed out' }

// logs: what tallyLogs returned. logsArtifacts: the names of the artifacts the note looked for.
export function buildNote({ kind, jobResult, runUrl, logs, agentLogin, logsArtifacts }) {
  const tally = logs?.tally ?? null
  const outcome = OUTCOMES[jobResult] ?? `ended with the result \`${jobResult}\``
  const lines = []
  if (kind === 'review') {
    lines.push(`⚠️ The [review run](${runUrl}) ${outcome} before a review could be submitted. ` +
      `\`${agentLogin}\` was removed as a reviewer so the pending request does not block this pull request; ` +
      'add it back as a reviewer at any time to run the review again.')
  } else {
    lines.push(`⚠️ The [session run](${runUrl}) ${outcome}, so the request did not complete.`)
  }
  lines.push('')
  const rateLimits = formatRateLimits(tally)
  if (!tally) {
    const names = logsArtifacts.map((name) => `\`${name}\``).join(' or ')
    lines.push(`No ${names} artifact was uploaded, so the HTTP 429 (rate limit) errors could not be counted.`)
  } else if (!rateLimits) {
    lines.push('The session logs show no HTTP 429 (rate limit) error.')
  } else {
    lines.push(rateLimits)
    if (tally.rejected) {
      lines.push('', 'The model gateway refused requests with HTTP 429, which can explain the failure: ' +
        'retry later, the cause is likely not in this thread.')
      if (tally.lastMessage) lines.push('', `The last answer of the gateway: \`${tally.lastMessage.replaceAll('`', "'")}\``)
    }
  }
  if (logs) {
    const names = logs.artifacts.map((name) => `\`${name}\``).join(' and ')
    lines.push('', `The run's ${names} ${logs.artifacts.length === 1 ? 'artifact has' : 'artifacts have'} the detail.`)
  }
  return lines.join('\n')
}

// A failed review submits no review, so the request would stay pending, and a pending request
// can block the merge. Best-effort: the note must still be written when GitHub refuses. The
// team is withdrawn with the reviewer, and the reviewer alone when the team is not requested.
async function withdrawReviewRequest({ github, core, owner, repo, number, reviewer, team }) {
  const pull_number = number
  try {
    await github.rest.pulls.removeRequestedReviewers({ owner, repo, pull_number,
      reviewers: [reviewer], team_reviewers: team ? [team] : [] })
    core.info(`withdrew the review request of ${reviewer}${team ? ` and of team ${team}` : ''}`)
  } catch (error) {
    core.info(`withdrawal with the team refused (${error.message}): withdrawing the reviewer alone`)
    try {
      await github.rest.pulls.removeRequestedReviewers({ owner, repo, pull_number, reviewers: [reviewer] })
      core.info(`withdrew the review request of ${reviewer}`)
    } catch (again) { core.warning(`no review request withdrawn: ${again.message}`) }
  }
}

// env: KIND, REPOSITORY, NUMBER, JOB_RESULT, AGENT_LOGIN, REVIEWER_TEAM, LOGS_ARTIFACT,
// SETUP_LOGS_ARTIFACT, LOGS_DIR, STATUS_MARKER and the GITHUB_* variables of the runner.
export async function postFailureNote({ github, core, env = process.env }) {
  const [owner, repo] = env.REPOSITORY.split('/')
  const number = Number(env.NUMBER)
  const runUrl = `${env.GITHUB_SERVER_URL}/${env.GITHUB_REPOSITORY}/actions/runs/${env.GITHUB_RUN_ID}`
  const logs = tallyLogs(env.LOGS_DIR)
  core.info(`HTTP 429 tally: ${logs ? JSON.stringify(logs) : 'no stream file and no setup result'}`)
  const logsArtifacts = [env.LOGS_ARTIFACT, env.SETUP_LOGS_ARTIFACT].filter(Boolean)
  const note = buildNote({ kind: env.KIND, jobResult: env.JOB_RESULT, runUrl, logs,
    agentLogin: env.AGENT_LOGIN, logsArtifacts })
  const comments = await github.paginate(github.rest.issues.listComments,
    { owner, repo, issue_number: number, per_page: 100 })

  if (env.KIND === 'review') {
    await withdrawReviewRequest({ github, core, owner, repo, number, reviewer: env.AGENT_LOGIN, team: env.REVIEWER_TEAM })
    // The marker stays the last line: it is how the sticky-comment steps find the comment.
    const marker = env.STATUS_MARKER
    const body = `${note}\n${marker}`
    const sticky = comments.find((comment) => (comment.body ?? '').includes(marker))
    if (sticky) await github.rest.issues.updateComment({ owner, repo, comment_id: sticky.id, body })
    else await github.rest.issues.createComment({ owner, repo, issue_number: number, body })
    core.info(`${sticky ? 'updated' : 'created'} the status comment of ${env.REPOSITORY}#${number}`)
    return
  }

  const taskMarker = `<!-- cortex-issue-agent-task run:${env.GITHUB_RUN_ID} -->`
  const task = comments.find((comment) => (comment.body ?? '').includes(taskMarker))
  if (task) {
    await github.rest.issues.updateComment({ owner, repo, comment_id: task.id, body: withProgress(task.body, note) })
    core.info(`wrote the failure on the task comment of ${env.REPOSITORY}#${number}`)
  } else {
    const body = `${note}\n<!-- jahia-ai-failure-note run:${env.GITHUB_RUN_ID} -->`
    await github.rest.issues.createComment({ owner, repo, issue_number: number, body })
    core.info(`no task comment on ${env.REPOSITORY}#${number}: posted the failure as a new comment`)
  }
}

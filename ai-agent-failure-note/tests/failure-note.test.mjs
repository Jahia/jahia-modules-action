import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { buildNote, postFailureNote, tallyLogs } from '../src/failure-note.mjs'
import { formatRateLimits, newTally, noteRateLimit, tallyStream } from '../src/rate-limits.mjs'

const retry = (status) => ({ type: 'system', subtype: 'api_retry', attempt: 1, max_retries: 10, error_status: status, error: 'rate_limit' })
const rejection = (parent = null) => ({
  type: 'assistant', error: 'rate_limit', parent_tool_use_id: parent,
  message: { model: '<synthetic>', content: [{ type: 'text', text: 'API Error: Request rejected (429) · No deployments available' }] },
})
const stream = (...events) => events.map((event) => JSON.stringify(event)).join('\n') + '\n'

test('counts 429 retries and rejections, and the rejections of subagents apart', () => {
  const tally = tallyStream(stream(retry(429), retry(429), retry(529), rejection(), rejection('call_1'),
    { type: 'assistant', message: { model: 'm', content: [{ type: 'text', text: 'all fine' }] } }) + 'not json\n')
  assert.deepEqual(tally, { retries: 2, rejected: 2, rejectedInSubagents: 1 })
})

test('reads a rejection from its text when the event carries no error field', () => {
  const tally = newTally()
  const event = rejection()
  delete event.error
  noteRateLimit(event, tally)
  assert.equal(tally.rejected, 1)
})

test('formats nothing for a run without 429, and singular and plural forms', () => {
  assert.equal(formatRateLimits(newTally()), '')
  assert.equal(formatRateLimits(null), '')
  assert.equal(formatRateLimits({ retries: 1, rejected: 0, rejectedInSubagents: 0 }), '⚠️ HTTP 429 (rate limit): 1 retry')
  assert.equal(formatRateLimits({ retries: 130, rejected: 21, rejectedInSubagents: 21 }),
    '⚠️ HTTP 429 (rate limit): 130 retries · 21 requests rejected after all retries (21 in subagents)')
})

test('sums the stream files of the artifact, and gives null without one', () => {
  const dir = mkdtempSync(join(tmpdir(), 'failure-note-'))
  assert.equal(tallyLogs(dir), null)
  assert.equal(tallyLogs(join(dir, 'missing')), null)
  mkdirSync(join(dir, 'nested'))
  writeFileSync(join(dir, 'review.stream.jsonl'), stream(retry(429)))
  writeFileSync(join(dir, 'nested', 'session.stream.jsonl'), stream(retry(429), rejection()))
  writeFileSync(join(dir, 'review.transcript.log'), stream(retry(429)))
  assert.deepEqual(tallyLogs(dir), { retries: 2, rejected: 1, rejectedInSubagents: 0 })
})

const base = { runUrl: 'https://example.test/run', agentLogin: 'bot', logsArtifact: 'logs' }

test('the note names the outcome, the counts and the likely cause', () => {
  const note = buildNote({ ...base, kind: 'session', jobResult: 'cancelled', tally: { retries: 3, rejected: 1, rejectedInSubagents: 0 } })
  assert.match(note, /\[session run\]\(https:\/\/example.test\/run\) was cancelled or timed out/)
  assert.match(note, /3 retries · 1 request rejected/)
  assert.match(note, /lack of capacity/)
  assert.match(note, /`logs` artifact has the detail/)
})

test('the note says when there is no 429, and when it could not count', () => {
  assert.match(buildNote({ ...base, kind: 'review', jobResult: 'failure', tally: newTally() }), /show no HTTP 429/)
  const missing = buildNote({ ...base, kind: 'review', jobResult: 'failure', tally: null })
  assert.match(missing, /`bot` was removed as a reviewer/)
  assert.match(missing, /No `logs` artifact was uploaded/)
})

const fakeGithub = (comments) => {
  const calls = []
  const record = (name) => async (args) => { calls.push({ name, ...args }); return {} }
  return {
    calls,
    paginate: async () => comments,
    rest: {
      issues: { listComments: () => {}, updateComment: record('update'), createComment: record('create') },
      pulls: { removeRequestedReviewers: record('withdraw') },
    },
  }
}
const core = { info: () => {}, warning: () => {} }
const env = (extra) => ({ REPOSITORY: 'o/r', NUMBER: '7', JOB_RESULT: 'failure', AGENT_LOGIN: 'bot', LOGS_ARTIFACT: 'logs',
  LOGS_DIR: '', GITHUB_SERVER_URL: 'https://github.com', GITHUB_REPOSITORY: 'o/r', GITHUB_RUN_ID: '42', ...extra })

test('a review withdraws the request and rewrites the sticky comment with its marker last', async () => {
  const marker = '<!-- Sticky Pull Request Commentai-pr-review-status -->'
  const github = fakeGithub([{ id: 1, body: 'other' }, { id: 2, body: `🤖 Review in progress\n${marker}` }])
  await postFailureNote({ github, core, env: env({ KIND: 'review', STATUS_MARKER: marker, REVIEWER_TEAM: 'team' }) })
  assert.deepEqual(github.calls[0], { name: 'withdraw', owner: 'o', repo: 'r', pull_number: 7, reviewers: ['bot'], team_reviewers: ['team'] })
  assert.equal(github.calls[1].name, 'update')
  assert.equal(github.calls[1].comment_id, 2)
  assert.ok(github.calls[1].body.endsWith(`\n${marker}`))
})

test('a session replaces the progress lines of its task comment and keeps the footer', async () => {
  const body = 'Working on it\n\n<!-- cortex-issue-agent-progress -->\n⏱ 3:00 elapsed\n\n<!-- cortex-issue-agent-footer -->\n<sub>footer</sub>\n<!-- cortex-issue-agent-task run:42 -->'
  const github = fakeGithub([{ id: 9, body }])
  await postFailureNote({ github, core, env: env({ KIND: 'session' }) })
  const [call] = github.calls
  assert.equal(call.name, 'update')
  assert.ok(call.body.startsWith('Working on it\n\n<!-- cortex-issue-agent-progress -->\n⚠️ The [session run]'))
  assert.ok(!call.body.includes('3:00 elapsed'))
  assert.ok(call.body.includes('<sub>footer</sub>'))
})

test('a session without a task comment posts a new comment that no re-run takes for its own', async () => {
  const github = fakeGithub([{ id: 9, body: '<!-- cortex-issue-agent-task run:41 -->' }])
  await postFailureNote({ github, core, env: env({ KIND: 'session' }) })
  const [call] = github.calls
  assert.equal(call.name, 'create')
  assert.equal(call.issue_number, 7)
  assert.ok(call.body.endsWith('<!-- jahia-ai-failure-note run:42 -->'))
  assert.ok(!call.body.includes('cortex-issue-agent-task'))
})

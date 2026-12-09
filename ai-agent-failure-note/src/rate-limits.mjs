// Count the HTTP 429 (rate limit) answers of the model gateway in a Claude Code stream-json
// run. Two events carry them: a `system/api_retry` event for each retry the CLI makes, and a
// synthetic assistant message once a request has used all its retries and is rejected. A
// rejection in a subagent ends that subagent, and one in the main thread ends the session.
// The result of a setup check (`--output-format json`) carries a rejection as `api_error_status`.
// The message of the last rejection is kept, because the gateway says there why it refused,
// such as a usage limit and the time it ends.
//
// Shared by the progress sidecars of ai-pr-review and ai-issue-agent/run, and by the failure
// note of this action, so the comment and the note give the same numbers.

export const newTally = () => ({ retries: 0, rejected: 0, rejectedInSubagents: 0, rejectedAtSetup: 0, lastMessage: '' })

const squash = (text) => String(text ?? '').split(/\s+/).join(' ').trim().slice(0, 400)

const isErrorText = (block) => block?.type === 'text' && /^API Error\b/.test(block.text ?? '')

const isRejection = (event) => {
  if (event.error === 'rate_limit') return true
  return (event.message?.content ?? []).some((block) => isErrorText(block) && block.text.includes('(429)'))
}

export function noteRateLimit(event, tally) {
  if (typeof event !== 'object' || event === null) return
  if (event.type === 'system' && event.subtype === 'api_retry' && Number(event.error_status) === 429) {
    tally.retries += 1
  } else if (event.type === 'assistant' && isRejection(event)) {
    tally.rejected += 1
    if (event.parent_tool_use_id) tally.rejectedInSubagents += 1
    const text = (event.message?.content ?? []).find(isErrorText)?.text
    if (text) tally.lastMessage = squash(text)
  }
}

// The tally of the result of one setup check, read as text.
export function tallySetupResult(text) {
  const tally = newTally()
  let result
  try { result = JSON.parse(text) } catch { return tally }
  if (Number(result?.api_error_status) === 429) {
    tally.rejected = 1
    tally.rejectedAtSetup = 1
    tally.lastMessage = squash(result.result)
  }
  return tally
}

// The sum of tallies, in their order: the last message is that of the last one that has one.
export function addTallies(tallies) {
  const sum = newTally()
  for (const one of tallies) {
    for (const key of ['retries', 'rejected', 'rejectedInSubagents', 'rejectedAtSetup']) sum[key] += one[key] ?? 0
    if (one.lastMessage) sum.lastMessage = one.lastMessage
  }
  return sum
}

// The tally of a whole stream file, read as text. A malformed line is skipped.
export function tallyStream(text) {
  const tally = newTally()
  for (const line of text.split('\n')) {
    if (!line.trim()) continue
    try { noteRateLimit(JSON.parse(line), tally) } catch { /* not an event */ }
  }
  return tally
}

// One line for a comment, or '' when the run met no 429.
export function formatRateLimits(tally) {
  if (!tally || (tally.retries === 0 && tally.rejected === 0)) return ''
  const parts = []
  if (tally.retries) parts.push(`${tally.retries} ${tally.retries === 1 ? 'retry' : 'retries'}`)
  if (tally.rejected) {
    let text = `${tally.rejected} ${tally.rejected === 1 ? 'request' : 'requests'} rejected after all retries`
    const where = []
    if (tally.rejectedAtSetup) where.push(`${tally.rejectedAtSetup} at the setup checks`)
    if (tally.rejectedInSubagents) where.push(`${tally.rejectedInSubagents} in subagents`)
    if (where.length) text += ` (${where.join(', ')})`
    parts.push(text)
  }
  return `⚠️ HTTP 429 (rate limit): ${parts.join(' · ')}`
}

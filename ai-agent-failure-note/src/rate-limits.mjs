// Count the HTTP 429 (rate limit) answers of the model gateway in a Claude Code stream-json
// run. Two events carry them: a `system/api_retry` event for each retry the CLI makes, and a
// synthetic assistant message once a request has used all its retries and is rejected. A
// rejection in a subagent ends that subagent, and one in the main thread ends the session.
//
// Shared by the progress sidecars of ai-pr-review and ai-issue-agent/run, and by the failure
// note of this action, so the comment and the note give the same numbers.

export const newTally = () => ({ retries: 0, rejected: 0, rejectedInSubagents: 0 })

const isRejection = (event) => {
  if (event.error === 'rate_limit') return true
  return (event.message?.content ?? []).some(
    (block) => block?.type === 'text' && /^API Error\b/.test(block.text ?? '') && block.text.includes('(429)'),
  )
}

export function noteRateLimit(event, tally) {
  if (typeof event !== 'object' || event === null) return
  if (event.type === 'system' && event.subtype === 'api_retry' && Number(event.error_status) === 429) {
    tally.retries += 1
  } else if (event.type === 'assistant' && isRejection(event)) {
    tally.rejected += 1
    if (event.parent_tool_use_id) tally.rejectedInSubagents += 1
  }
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
  let text = `⚠️ HTTP 429 (rate limit): ${tally.retries} ${tally.retries === 1 ? 'retry' : 'retries'}`
  if (tally.rejected) {
    text += ` · ${tally.rejected} ${tally.rejected === 1 ? 'request' : 'requests'} rejected after all retries`
    if (tally.rejectedInSubagents) text += ` (${tally.rejectedInSubagents} in subagents)`
  }
  return text
}

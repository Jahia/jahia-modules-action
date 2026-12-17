// The state of the session's task comment: `missing` before the agent opens it, `working` while
// its first heading reads `### 🔧 Working · <profile>`, and `closed` once the agent writes another
// state there (Done, Needs your input, Stopped).
//
// The final check of action.yml imports it. The vibe harness runs it as a command between two
// turns of a session (AGENT_CONTINUE_CHECK), on github-script's own Node, the one
// process.execPath gave the context step: `node task-state.mjs pending` prints the state, and
// exits 0 when the work remains (missing or working), 1 when the comment is closed, and 2 when
// the state cannot be read.
import { pathToFileURL } from 'node:url'

export const WORKING = /🔧|\bWorking\b/

export function headingState(body) {
  const heading = (body ?? '').split(/\r?\n/).find((line) => /^#{1,6}\s/.test(line.trim()))
  return heading !== undefined && WORKING.test(heading) ? 'working' : 'closed'
}

// The last comment that carries the marker answers: the agent edits one comment in place.
export function taskState(comments, marker) {
  const matches = comments.filter((comment) => (comment.body ?? '').includes(marker))
  if (matches.length === 0) return 'missing'
  return headingState(matches[matches.length - 1].body)
}

export async function fetchComments({ repository, issueNumber, token }) {
  const comments = []
  for (let page = 1; page <= 10; page += 1) {
    const url = `https://api.github.com/repos/${repository}/issues/${issueNumber}/comments?per_page=100&page=${page}`
    const response = await fetch(url, {
      headers: { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'User-Agent': 'jahia-ai-issue-agent' },
      signal: AbortSignal.timeout(10000),
    })
    if (!response.ok) throw new Error(`GET ${url}: HTTP ${response.status}`)
    const batch = await response.json()
    comments.push(...batch)
    if (batch.length < 100) break
  }
  return comments
}

async function main() {
  const { REPOSITORY, ISSUE_NUMBER, TASK_MARKER, GH_TOKEN } = process.env
  if (!REPOSITORY || !ISSUE_NUMBER || !TASK_MARKER || !GH_TOKEN) {
    console.error('task-state: REPOSITORY, ISSUE_NUMBER, TASK_MARKER and GH_TOKEN are required')
    return 2
  }
  try {
    const comments = await fetchComments({ repository: REPOSITORY, issueNumber: ISSUE_NUMBER, token: GH_TOKEN })
    const state = taskState(comments, TASK_MARKER)
    console.log(state)
    if (process.argv[2] === 'pending') return state === 'closed' ? 1 : 0
    return 0
  } catch (error) {
    console.error(`task-state: ${error.message}`)
    return 2
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = await main()
}

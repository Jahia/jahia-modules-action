import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

// Prints the triage session to the job log as it runs. jahia-ai-triage writes the stream-json of
// its Claude Code session to <directory>/transcript-<stamp>.jsonl and prints nothing until the
// end, so this follows the newest transcript of the run. On Vibe, vibeTriage.ts writes the
// streaming output of Vibe to the same kind of file. The lines match the progress.jq filters of
// the harnesses: what the agent says, each tool it calls, and the result.

const PREFIX = '[triage]'
const POLL_MS = 1000

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

export const formatEvent = (line: string): string[] => {
  let event: unknown
  try {
    event = JSON.parse(line)
  } catch {
    return []
  }
  if (!isRecord(event)) return []
  if (event.type === 'assistant' && isRecord(event.message)) {
    const content = Array.isArray(event.message.content) ? event.message.content : []
    return content.flatMap((part: unknown): string[] => {
      if (!isRecord(part)) return []
      if (part.type === 'tool_use') {
        return [
          `${PREFIX} → ${String(part.name)} ${JSON.stringify(part.input ?? {}).slice(0, 160)}`,
        ]
      }
      if (part.type === 'text' && typeof part.text === 'string') {
        return part.text
          .split('\n')
          .filter((text) => text.length > 0)
          .map((text) => `${PREFIX} ${text.slice(0, 300)}`)
      }
      return []
    })
  }
  // The streaming output of Vibe: an assistant message, and an effect (a tool call) once done.
  if (event.type === 'message' && event.role === 'assistant') {
    const content = Array.isArray(event.content) ? event.content : []
    return content
      .flatMap((part: unknown) =>
        isRecord(part) && typeof part.text === 'string' ? [part.text] : [],
      )
      .join('')
      .split('\n')
      .filter((text) => text.length > 0)
      .map((text) => `${PREFIX} ${text.slice(0, 300)}`)
  }
  if (event.type === 'effect' && isRecord(event.state) && typeof event.state.status === 'string') {
    if (event.state.status === 'running') return []
    const detail = isRecord(event.detail) ? event.detail : {}
    const display = isRecord(detail.display) ? detail.display : {}
    const title = typeof event.title === 'string' ? event.title : ''
    const summary = typeof display.summary === 'string' ? display.summary : title
    return [`${PREFIX} → ${event.state.status}: ${summary.slice(0, 160)}`]
  }
  if (event.type === 'result') {
    const minutes = Math.floor(((Number(event.duration_ms) || 0) / 60000) * 10) / 10
    const turns = typeof event.num_turns === 'number' ? String(event.num_turns) : '?'
    const subtype = typeof event.subtype === 'string' ? event.subtype : 'result'
    return [`${PREFIX} done: ${subtype}, ${turns} turns in ${String(minutes)}m`]
  }
  return []
}

export interface TranscriptFollower {
  stop: () => void
}

// Follows the newest transcript modified since `sinceMs`, and writes each line formatEvent gives.
// stop() reads what is left, so the end of the session reaches the log before the decision.
export const followTranscript = (
  directory: string,
  sinceMs: number,
  write: (line: string) => void,
): TranscriptFollower => {
  let path = ''
  let offset = 0
  let partial = ''

  const newest = (): string => {
    if (!existsSync(directory)) return ''
    const candidates = readdirSync(directory)
      .filter((name) => name.startsWith('transcript-') && name.endsWith('.jsonl'))
      .map((name) => join(directory, name))
      .map((file) => ({ file, mtime: statSync(file).mtimeMs }))
      .filter((entry) => entry.mtime >= sinceMs)
      .sort((a, b) => b.mtime - a.mtime)
    return candidates[0]?.file ?? ''
  }

  const read = (): void => {
    try {
      if (path === '') path = newest()
      if (path === '') return
      const buffer = readFileSync(path)
      if (buffer.length <= offset) return
      const text = partial + buffer.subarray(offset).toString('utf8')
      offset = buffer.length
      const lines = text.split('\n')
      partial = lines.pop() ?? ''
      for (const line of lines) for (const out of formatEvent(line)) write(out)
    } catch {
      // A transcript that cannot be read leaves the log quiet; the decision does not depend on it.
    }
  }

  const timer = setInterval(read, POLL_MS)
  return {
    stop: () => {
      clearInterval(timer)
      read()
      if (partial !== '') for (const out of formatEvent(partial)) write(out)
      partial = ''
    },
  }
}

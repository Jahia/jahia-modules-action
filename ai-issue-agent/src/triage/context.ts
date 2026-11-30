import { selectableRunners } from '../runners'
import type { Origin, Trigger } from './plan'

// What the triage reads about a request: the thread, and the comment or the event that raised it.
// The event of the workflow already holds both, so the dispatch makes no API call to build the
// context. A review request and a label carry no comment, so their request line is synthesized
// here, and the session reads the thread itself.

export interface ParsedEvent {
  origin: Origin
  title: string
  labels: string[]
  body: string
  // The whole request. The triage reads a cut of it, the session the whole.
  request: string
  author: string
  defaultBranch: string
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const text = (value: unknown): string => (typeof value === 'string' ? value : '')

const integer = (value: unknown, what: string): number => {
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 1) {
    throw new Error(`the event has no valid ${what}`)
  }
  return value
}

const labelNames = (value: unknown): string[] =>
  Array.isArray(value)
    ? value
        .map((label): string => (isRecord(label) ? text(label.name) : text(label)))
        .filter((name) => name !== '')
    : []

const readMention = (
  event: Record<string, unknown>,
  kind: 'issue' | 'pull_request',
): ParsedEvent => {
  const { issue, comment, repository } = event
  if (!isRecord(issue) || !isRecord(comment) || !isRecord(repository)) {
    throw new Error('the event is not an issue comment event')
  }
  const repo = text(repository.full_name)
  if (repo === '') throw new Error('the event names no repository')
  return {
    origin: {
      repo,
      number: integer(issue.number, 'issue number'),
      kind,
      comment_id: integer(comment.id, 'comment id'),
    },
    title: text(issue.title),
    labels: labelNames(issue.labels),
    body: text(issue.body),
    request: text(comment.body),
    author: isRecord(comment.user) ? text(comment.user.login) || '?' : '?',
    defaultBranch: text(repository.default_branch) || 'main',
  }
}

const REQUEST_OF_TRIGGER: Record<Exclude<Trigger, 'mention'>, string> = {
  review: 'A review of this pull request was requested from the AI reviewer account.',
  summary: 'A TL;DR of this thread was requested through its label.',
}

// A review request or a label event: the thread is the pull request or the issue of the event, and
// its kind comes from the event, because a label lands on both.
const readThread = (
  event: Record<string, unknown>,
  trigger: Exclude<Trigger, 'mention'>,
): ParsedEvent => {
  const thread = isRecord(event.pull_request) ? event.pull_request : event.issue
  const { repository } = event
  if (!isRecord(thread) || !isRecord(repository)) {
    throw new Error(`the event carries no thread for a ${trigger}`)
  }
  const repo = text(repository.full_name)
  if (repo === '') throw new Error('the event names no repository')
  return {
    origin: {
      repo,
      number: integer(thread.number, 'thread number'),
      kind: isRecord(event.pull_request) ? 'pull_request' : 'issue',
    },
    title: text(thread.title),
    labels: labelNames(thread.labels),
    body: text(thread.body),
    request: REQUEST_OF_TRIGGER[trigger],
    author: isRecord(event.sender) ? text(event.sender.login) || '?' : '?',
    defaultBranch: text(repository.default_branch) || 'main',
  }
}

export const readEvent = (
  event: unknown,
  kind: 'issue' | 'pull_request',
  trigger: Trigger = 'mention',
): ParsedEvent => {
  if (!isRecord(event)) throw new Error('the event is not an object')
  return trigger === 'mention' ? readMention(event, kind) : readThread(event, trigger)
}

// The limits of the schema of the context. The tool cuts a longer text too, and a cut here keeps a
// long thread from being refused for its length.
const MAX_BODY = 4000
const MAX_REQUEST = 2000

export interface TriageContext {
  trigger?: Trigger
  origin: Origin
  title: string
  labels: string[]
  body: string
  request: string
  remaining_budget_seconds?: number
  // The flavours the triage may pick, with their capacity.
  runners: ReturnType<typeof selectableRunners>
}

// An empty input is a caller that knows no budget, never a zero-second budget: Number('') is 0,
// and a zero budget makes the tool reject every sized decision as over it.
export const parseRemainingSeconds = (input: string): number =>
  input === '' ? Number.NaN : Number(input)

// A mention sends no trigger field, so its context stays the one a cortex without the field accepts.
export const buildContext = (
  parsed: ParsedEvent,
  remainingSeconds: number,
  trigger: Trigger = 'mention',
): TriageContext => ({
  ...(trigger === 'mention' ? {} : { trigger }),
  runners: selectableRunners(),
  origin: parsed.origin,
  title: parsed.title,
  labels: parsed.labels,
  body: parsed.body.slice(0, MAX_BODY),
  request: parsed.request.slice(0, MAX_REQUEST),
  ...(Number.isFinite(remainingSeconds) && remainingSeconds >= 0
    ? { remaining_budget_seconds: Math.floor(remainingSeconds) }
    : {}),
})

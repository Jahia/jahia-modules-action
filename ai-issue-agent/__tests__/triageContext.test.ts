import { RUNNER_FLAVOURS } from '../src/runners'
import { buildContext, parseRemainingSeconds, readEvent } from '../src/triage/context'

const event = (overrides: Record<string, unknown> = {}): Record<string, unknown> => ({
  issue: {
    number: 721,
    title: 'test: a throwaway thread',
    body: 'The description.',
    labels: [{ name: 'bug' }, 'plain', { name: '' }, { color: 'red' }],
  },
  comment: { id: 99, body: '@jahia-ai please do it', user: { login: 'someone' } },
  repository: { full_name: 'Jahia/sandbox', default_branch: 'main' },
  ...overrides,
})

describe('readEvent', () => {
  it('reads the thread, the comment and the repository', () => {
    expect(readEvent(event(), 'issue')).toEqual({
      origin: { repo: 'Jahia/sandbox', number: 721, kind: 'issue', comment_id: 99 },
      title: 'test: a throwaway thread',
      labels: ['bug', 'plain'],
      body: 'The description.',
      request: '@jahia-ai please do it',
      author: 'someone',
      defaultBranch: 'main',
    })
  })

  it('takes the kind from the guard and not from the event', () => {
    expect(readEvent(event(), 'pull_request').origin.kind).toBe('pull_request')
  })

  it('takes the default branch of the repository, and main when it is missing', () => {
    expect(
      readEvent(event({ repository: { full_name: 'Jahia/x', default_branch: 'master' } }), 'issue')
        .defaultBranch,
    ).toBe('master')
    expect(readEvent(event({ repository: { full_name: 'Jahia/x' } }), 'issue').defaultBranch).toBe(
      'main',
    )
  })

  it('writes a question mark for an author that the event does not name', () => {
    expect(readEvent(event({ comment: { id: 5, body: 'x' } }), 'issue').author).toBe('?')
  })

  it('tolerates an issue with no body and no labels', () => {
    const parsed = readEvent(event({ issue: { number: 3, title: 't', body: null } }), 'issue')
    expect(parsed.body).toBe('')
    expect(parsed.labels).toEqual([])
  })

  it.each([
    ['a string', 'event'],
    ['an event without a comment', { issue: { number: 1 }, repository: { full_name: 'a/b' } }],
    ['an event without an issue', { comment: { id: 1 }, repository: { full_name: 'a/b' } }],
    ['an event without a repository', { issue: { number: 1 }, comment: { id: 1 } }],
    ['a repository with no name', event({ repository: { default_branch: 'main' } })],
    ['an issue number of zero', event({ issue: { number: 0 } })],
    ['a comment id that is a string', event({ comment: { id: '99' } })],
  ])('refuses %s', (_name, value) => {
    expect(() => readEvent(value, 'issue')).toThrow()
  })
})

describe('buildContext', () => {
  const parsed = readEvent(event(), 'issue')

  it('builds the context of the schema', () => {
    expect(buildContext(parsed, 5400)).toEqual({
      origin: parsed.origin,
      title: 'test: a throwaway thread',
      labels: ['bug', 'plain'],
      body: 'The description.',
      request: '@jahia-ai please do it',
      remaining_budget_seconds: 5400,
      runners: [
        { name: 'default', vcpu: 8, memory_gib: 32, use: expect.any(String) as string },
        { name: 'small', vcpu: 2, memory_gib: 8, use: expect.any(String) as string },
      ],
    })
  })

  it('offers the triage only the flavours it may pick', () => {
    const names = buildContext(parsed, 0).runners.map((runner) => runner.name)
    expect(names).toEqual(
      RUNNER_FLAVOURS.filter((flavour) => flavour.agentSelectable).map((flavour) => flavour.name),
    )
  })

  it('cuts a long description and a long request to the limits of the schema', () => {
    const long = { ...parsed, body: 'b'.repeat(9000), request: 'r'.repeat(9000) }
    const context = buildContext(long, 100)
    expect(context.body).toHaveLength(4000)
    expect(context.request).toHaveLength(2000)
  })

  it('leaves out a remaining budget that is unknown or negative', () => {
    expect(buildContext(parsed, Number.NaN)).not.toHaveProperty('remaining_budget_seconds')
    expect(buildContext(parsed, -1)).not.toHaveProperty('remaining_budget_seconds')
  })

  it('rounds the remaining budget down, and accepts zero', () => {
    expect(buildContext(parsed, 12.9).remaining_budget_seconds).toBe(12)
    expect(buildContext(parsed, 0).remaining_budget_seconds).toBe(0)
  })
})

describe('parseRemainingSeconds', () => {
  it('reads a number', () => {
    expect(parseRemainingSeconds('3587')).toBe(3587)
  })

  it('reads an empty input as no known budget, never as a zero budget', () => {
    const parsed = readEvent(event(), 'issue')
    expect(parseRemainingSeconds('')).toBeNaN()
    expect(buildContext(parsed, parseRemainingSeconds(''))).not.toHaveProperty(
      'remaining_budget_seconds',
    )
  })
})

const reviewEvent = (overrides: Record<string, unknown> = {}): Record<string, unknown> => ({
  pull_request: {
    number: 902,
    title: 'fix: close the pool',
    body: 'Closes the pool.',
    labels: [{ name: 'bug' }],
  },
  sender: { login: 'someone' },
  repository: { full_name: 'Jahia/sandbox', default_branch: 'main' },
  ...overrides,
})

describe('readEvent of a review request and of a label', () => {
  it('reads the pull request of a review request, with a synthesized request and no comment', () => {
    const parsed = readEvent(reviewEvent(), 'issue', 'review')
    expect(parsed.origin).toEqual({ repo: 'Jahia/sandbox', number: 902, kind: 'pull_request' })
    expect(parsed.request).toContain('review of this pull request')
    expect(parsed.author).toBe('someone')
  })

  it('reads the issue of a label event, and its kind comes from the event', () => {
    const event = {
      issue: { number: 903, title: 't', body: 'b', labels: [] },
      sender: { login: 'someone' },
      repository: { full_name: 'Jahia/sandbox', default_branch: 'main' },
    }
    const parsed = readEvent(event, 'issue', 'summary')
    expect(parsed.origin).toEqual({ repo: 'Jahia/sandbox', number: 903, kind: 'issue' })
    expect(parsed.request).toContain('TL;DR')
  })

  it('refuses an event that carries no thread', () => {
    expect(() => readEvent({ repository: { full_name: 'Jahia/x' } }, 'issue', 'review')).toThrow(
      'no thread',
    )
  })
})

describe('buildContext and the trigger', () => {
  it('sends no trigger field for a mention, and names the two others', () => {
    const parsed = readEvent(event(), 'issue')
    expect('trigger' in buildContext(parsed, 600)).toBe(false)
    expect(buildContext(readEvent(reviewEvent(), 'issue', 'review'), 600, 'review').trigger).toBe(
      'review',
    )
  })
})

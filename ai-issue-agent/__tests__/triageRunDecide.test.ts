import { chmodSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { isDecision, runDecide } from '../src/triage/runDecide'

const DECISION = {
  version: 3,
  outcome: 'decision',
  fallback_reason: null,
  origin: { repo: 'Jahia/sandbox', number: 721, kind: 'issue', comment_id: 99 },
  persona: 'devops',
  runner: 'default',
  expected_minutes: 10,
  buffer_minutes: 15,
  timeout_minutes: 25,
  execution_repo: 'Jahia/sandbox',
  model_complexity: 'simple',
  prompt_brief: 'A short task.',
  reason: 'Short.',
}

// The decision without one field.
const without = (field: string): Record<string, unknown> =>
  Object.fromEntries(Object.entries(DECISION).filter(([key]) => key !== field))

// A throwaway program that stands for the tool, so the test starts no model.
const program = (body: string): { command: string; directory: string } => {
  const directory = mkdtempSync(join(tmpdir(), 'triage-tool-'))
  const command = join(directory, 'tool')
  writeFileSync(command, `#!/bin/sh\n${body}\n`)
  chmodSync(command, 0o755)
  return { command, directory }
}

const json = (value: unknown): string => `printf '%s' '${JSON.stringify(value)}'`

describe('runDecide', () => {
  it('returns the decision that the tool printed', async () => {
    const { command, directory } = program(json(DECISION))
    const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 5000 })
    expect(result).toEqual({ ok: true, decision: DECISION })
  })

  it('passes the arguments and runs in the directory it was given', async () => {
    const { command, directory } = program(
      `printf '%s' "$(printf '%s' '${JSON.stringify(DECISION)}' | sed "s|Short.|$* in $(pwd)|")"`,
    )
    const result = await runDecide({
      command,
      args: ['decide', '--context', 'c.json'],
      cwd: directory,
      timeoutMs: 5000,
    })
    expect(result.ok).toBe(true)
    if (result.ok) {
      expect(result.decision.reason).toContain('decide --context c.json')
      expect(result.decision.reason).toContain(directory.replace(/^\/private/, ''))
    }
  })

  describe('the harness of the tool', () => {
    // The reason of the printed decision carries the CORTEX_HARNESS that the tool saw.
    const harnessSeen = async (env: NodeJS.ProcessEnv): Promise<string> => {
      const { command, directory } = program(
        `printf '%s' "$(printf '%s' '${JSON.stringify(DECISION)}' | sed "s|Short.|harness=$CORTEX_HARNESS|")"`,
      )
      const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 5000, env })
      if (!result.ok) throw new Error(result.reason)
      return result.decision.reason
    }

    it('names claude-code when the environment names no harness', async () => {
      expect(await harnessSeen({ PATH: process.env.PATH })).toBe('harness=claude-code')
    })

    it('names claude-code when the environment names an empty harness', async () => {
      expect(await harnessSeen({ PATH: process.env.PATH, CORTEX_HARNESS: '' })).toBe(
        'harness=claude-code',
      )
    })

    it('keeps the harness that the environment names', async () => {
      expect(await harnessSeen({ PATH: process.env.PATH, CORTEX_HARNESS: 'other' })).toBe(
        'harness=other',
      )
    })
  })

  it('reports an exit status other than zero, with the last line of stderr', async () => {
    const { command, directory } = program("echo 'first' >&2; echo 'refused: not JSON' >&2; exit 2")
    const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 5000 })
    expect(result).toEqual({ ok: false, reason: 'the triage exited 2: refused: not JSON' })
  })

  it('reports an output that is not JSON', async () => {
    const { command, directory } = program('echo not json')
    const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 5000 })
    expect(result).toEqual({ ok: false, reason: 'the triage printed no JSON object' })
  })

  it('reports a decision that lacks a field the dispatch reads', async () => {
    const { command, directory } = program(json(without('runner')))
    const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 5000 })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.reason).toContain('lacks a field')
  })

  it('cuts a tool that outlives its wall clock, and does not wait for it', async () => {
    const { command, directory } = program('sleep 30')
    const started = Date.now()
    const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 400 })
    expect(Date.now() - started).toBeLessThan(5000)
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.reason).toContain('passed its wall clock')
  })

  it('cuts the children of the tool with it', async () => {
    // The shell starts a child and waits for it. Killing the shell alone would leave the child
    // holding the pipe open, and the run would end only when the child did.
    const { command, directory } = program('sleep 30 & wait')
    const started = Date.now()
    const result = await runDecide({ command, args: [], cwd: directory, timeoutMs: 400 })
    expect(Date.now() - started).toBeLessThan(5000)
    expect(result.ok).toBe(false)
  })

  it('reports a program that cannot start', async () => {
    const result = await runDecide({
      command: '/nonexistent/jahia-ai-triage',
      args: [],
      cwd: tmpdir(),
      timeoutMs: 5000,
    })
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.reason).toContain('did not start')
  })
})

describe('isDecision', () => {
  it('accepts a decision and a fallback', () => {
    expect(isDecision(DECISION)).toBe(true)
    expect(
      isDecision({
        ...DECISION,
        outcome: 'fallback',
        fallback_reason: 'session_failed',
        persona: null,
      }),
    ).toBe(true)
  })

  it.each([
    'outcome',
    'origin',
    'runner',
    'timeout_minutes',
    'model_complexity',
    'prompt_brief',
    'reason',
    'execution_repo',
  ])('refuses a decision without %s', (field) => {
    expect(isDecision(without(field))).toBe(false)
  })

  it('accepts a version 2 decision that still names a model, and ignores it', () => {
    // The cortex checkout moves to the version 3 contract after this change: during that
    // window, the decision of a triage still carries both fields.
    expect(isDecision({ ...DECISION, version: 2, model: 'haiku' })).toBe(true)
  })

  it.each([
    ['a runner that is not a name', { runner: ['self-hosted'] }],
    ['an unknown complexity', { model_complexity: 'standard' }],
    ['a timeout that is a string', { timeout_minutes: '25' }],
  ])('refuses %s', (_name, override) => {
    expect(isDecision({ ...DECISION, ...override })).toBe(false)
  })

  it('refuses what is not an object', () => {
    expect(isDecision(null)).toBe(false)
    expect(isDecision([DECISION])).toBe(false)
    expect(isDecision('decision')).toBe(false)
  })
})

describe('isDecision, the refusal and the comment', () => {
  it('accepts a refusal that names its reason, and refuses one that does not', () => {
    const refused = { ...DECISION, outcome: 'refused', refusal_reason: 'Harmful.' }
    expect(isDecision(refused)).toBe(true)
    expect(isDecision({ ...DECISION, outcome: 'refused' })).toBe(false)
  })

  it('accepts an origin without a comment id', () => {
    const origin = { repo: 'Jahia/sandbox', number: 721, kind: 'pull_request' }
    expect(isDecision({ ...DECISION, origin })).toBe(true)
  })
})

import { appendFileSync, mkdtempSync, utimesSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { followTranscript, formatEvent } from '../src/triage/followTranscript'

const assistant = (content: unknown[]): string =>
  JSON.stringify({ type: 'assistant', message: { content } })

describe('formatEvent', () => {
  it('prints each line of what the agent says', () => {
    expect(formatEvent(assistant([{ type: 'text', text: 'Reading the skill.\n\nDone.' }]))).toEqual(
      ['[triage] Reading the skill.', '[triage] Done.'],
    )
  })

  it('prints a tool call with its input', () => {
    expect(
      formatEvent(
        assistant([{ type: 'tool_use', name: 'Skill', input: { skill: 'jahia-ai-triage' } }]),
      ),
    ).toEqual(['[triage] → Skill {"skill":"jahia-ai-triage"}'])
  })

  it('prints the result of the session', () => {
    expect(
      formatEvent(
        JSON.stringify({ type: 'result', subtype: 'success', num_turns: 3, duration_ms: 42000 }),
      ),
    ).toEqual(['[triage] done: success, 3 turns in 0.7m'])
  })

  it('prints what a Vibe agent says, and each of its finished tool calls', () => {
    expect(
      formatEvent(
        JSON.stringify({
          type: 'message',
          role: 'assistant',
          content: [
            { type: 'text', text: '{"outcome":' },
            { type: 'text', text: ' "decision"}' },
          ],
        }),
      ),
    ).toEqual(['[triage] {"outcome": "decision"}'])
    expect(
      formatEvent(
        JSON.stringify({
          type: 'effect',
          state: { status: 'success' },
          detail: { display: { summary: 'skill jahia-ai-triage' } },
        }),
      ),
    ).toEqual(['[triage] → success: skill jahia-ai-triage'])
    expect(formatEvent(JSON.stringify({ type: 'effect', state: { status: 'running' } }))).toEqual(
      [],
    )
    expect(formatEvent(JSON.stringify({ type: 'message', role: 'user', content: [] }))).toEqual([])
  })

  it('prints nothing for a tool result, a system event or a line that is no JSON', () => {
    expect(formatEvent(JSON.stringify({ type: 'user', message: { content: [] } }))).toEqual([])
    expect(formatEvent(JSON.stringify({ type: 'system', subtype: 'init' }))).toEqual([])
    expect(formatEvent('not json')).toEqual([])
  })
})

describe('followTranscript', () => {
  it('prints the newest transcript of the run, the line that ends with no newline included', () => {
    const directory = mkdtempSync(join(tmpdir(), 'triage-transcript-'))
    const started = Date.now()
    const old = join(directory, 'transcript-20260101T000000000000.jsonl')
    writeFileSync(old, `${assistant([{ type: 'text', text: 'An earlier run.' }])}\n`)
    utimesSync(old, new Date(started - 60000), new Date(started - 60000))

    const lines: string[] = []
    const follower = followTranscript(directory, started, (line) => lines.push(line))
    const current = join(directory, 'transcript-20261217T130000000000.jsonl')
    writeFileSync(current, `${assistant([{ type: 'text', text: 'First.' }])}\n`)
    appendFileSync(
      current,
      JSON.stringify({ type: 'result', subtype: 'success', num_turns: 1, duration_ms: 6000 }),
    )
    follower.stop()

    expect(lines).toEqual(['[triage] First.', '[triage] done: success, 1 turns in 0.1m'])
  })

  it('prints nothing when the directory holds no transcript', () => {
    const lines: string[] = []
    const follower = followTranscript(join(tmpdir(), 'triage-no-such-dir'), Date.now(), (line) =>
      lines.push(line),
    )
    follower.stop()
    expect(lines).toEqual([])
  })
})

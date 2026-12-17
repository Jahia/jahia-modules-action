import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { tallyDeniedCalls } from '../src/denied-calls.mjs'

const tally = (events) => {
  const dir = mkdtempSync(join(tmpdir(), 'denied-calls-'))
  const streamFile = join(dir, 'session.stream.jsonl')
  const outputFile = join(dir, 'denied-calls.md')
  writeFileSync(streamFile, events.map((event) => JSON.stringify(event)).join('\n'))
  const count = tallyDeniedCalls({ streamFile, outputFile, label: 'Jahia-sandbox-1' })
  return { count, body: readFileSync(outputFile, 'utf8') }
}

test('a Claude Code permission_denied names the command of its call', () => {
  const { count, body } = tally([
    { type: 'assistant', message: { content: [{ type: 'tool_use', id: 't1', name: 'Bash', input: { command: 'gh api user' } }] } },
    { type: 'system', subtype: 'permission_denied', tool_use_id: 't1', tool_name: 'Bash', decision_reason_type: 'rule' },
  ])
  assert.equal(count, 1)
  assert.match(body, /\| Bash \| `gh api user` \| rule \|/)
})

test('a Vibe approval denied in a headless run is counted with its scope', () => {
  const { count, body } = tally([
    {
      type: 'callback',
      relatedEntryId: 'effect-1',
      detail: { kind: 'approval', effect: { toolName: 'file_system.bash' }, requiredPermissions: [{ scope: 'outside_directory' }] },
    },
    {
      type: 'effect',
      id: 'effect-1',
      title: 'file_system.bash',
      state: { status: 'failed', error: { code: 'tool_denied', message: 'Tool execution denied by approval callback' } },
      detail: { toolName: 'file_system.bash', input: { command: 'ls ..' } },
    },
    {
      type: 'effect',
      id: 'effect-2',
      state: { status: 'completed' },
      detail: { toolName: 'file_system.bash', input: { command: 'ls' } },
    },
  ])
  assert.equal(count, 1)
  assert.match(body, /\| file_system\.bash \| `ls \.\.` \| needs approval: outside_directory \|/)
})

test('a Vibe call refused by a hook keeps the reason of the hook', () => {
  const { count, body } = tally([
    {
      type: 'effect',
      id: 'effect-3',
      state: { status: 'failed', error: { message: "Tool 'bash' was denied by hook 'claude-code-bash-rules': no" } },
      detail: { toolName: 'file_system.bash', input: { command: 'gh api user' } },
    },
  ])
  assert.equal(count, 1)
  assert.match(body, /denied by hook/)
})

test('a Vibe tool that failed on its own is no denial', () => {
  const { count } = tally([
    { type: 'effect', id: 'effect-4', state: { status: 'failed', error: { message: 'No such file' } }, detail: { toolName: 'file_system.read_file' } },
  ])
  assert.equal(count, 0)
})

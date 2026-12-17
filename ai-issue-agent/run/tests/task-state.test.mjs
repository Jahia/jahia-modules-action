import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'

import { headingState, taskState } from '../src/task-state.mjs'

const MARKER = '<!-- cortex-issue-agent-task run:123 -->'
const comment = (heading) => ({ body: `${MARKER}\n${heading}\n\n**Request:** a request.\n**Result:** a result.` })

test('a heading in the working state reads working', () => {
  assert.equal(headingState('### 🔧 Working · QA\n\n**Result:** starting'), 'working')
  assert.equal(headingState('\r\n### 🔧 Working · Software Developer\r\n'), 'working')
})

test('a closed heading reads closed', () => {
  for (const heading of ['### ✅ Done · QA', '### ❓ Needs your input · QA', '### ⛔ Stopped · QA']) {
    assert.equal(headingState(`${heading}\n\n**Result:** done`), 'closed')
  }
})

test('only the first heading counts', () => {
  assert.equal(headingState('### ✅ Done · QA\n\n#### Working notes\n\nsome text'), 'closed')
})

test('a comment with no marker leaves the task missing', () => {
  assert.equal(taskState([{ body: '### 🔧 Working · QA' }, { body: null }], MARKER), 'missing')
})

test('the last comment with the marker answers', () => {
  assert.equal(taskState([comment('### 🔧 Working · QA')], MARKER), 'working')
  assert.equal(taskState([comment('### 🔧 Working · QA'), comment('### ✅ Done · QA')], MARKER), 'closed')
})

test('the command refuses to guess without its environment, and exits 2', () => {
  const script = fileURLToPath(new URL('../src/task-state.mjs', import.meta.url))
  const result = spawnSync(process.execPath, [script, 'pending'], { env: { PATH: process.env.PATH }, encoding: 'utf8' })
  assert.equal(result.status, 2)
  assert.match(result.stderr, /are required/)
})

import assert from 'node:assert/strict'
import { test } from 'node:test'

import { renderToolSurface } from '../src/tool-surface.mjs'

const surface = renderToolSurface('Read,Write,Bash(ls:*),Bash(cat:*)', 'Bash(git push --force*)')

test('the surface lists the allowed shell commands and the denied ones', () => {
  assert.match(surface, /- `ls`/)
  assert.match(surface, /git push --force/)
})

test('the surface says that a refused chain does not name the failing command', () => {
  assert.match(surface, /refused chain does not name the command that failed/)
})

test('the surface tells the agent to run a cortex tool by its command name', () => {
  assert.match(surface, /A cortex tool runs by its command name/)
  assert.match(surface, /tools\/<tool>\/bin\/<tool>/)
})

test('the surface names the commit tool of cortex by its old and its new name', () => {
  assert.match(surface, /`jahia-pr` or `cortex-pr` makes the commit/)
})

test('the surface names the two tools of cortex that run the verbs of a worktree', () => {
  assert.match(surface, /It also moves `acquire`, `current` and `release` from\s+`cortex-sources` to `cortex-worktree`/)
  assert.match(surface, /`cortex-worktree`, which lists the worktrees with `list`/)
  assert.match(surface, /The list allows the old and the new names: run the one that the\s+cortex skills name/)
})

test('the surface tells the agent to write files with the Write tool, never a redirect', () => {
  assert.match(surface, /redirect is always refused/)
  assert.match(surface, /Write or Edit tool/)
  assert.match(surface, /--body-file/)
})

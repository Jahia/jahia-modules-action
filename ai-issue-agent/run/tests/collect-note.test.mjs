import assert from 'node:assert/strict'
import { test } from 'node:test'

import { collectNote } from '../src/collect-note.mjs'

const URL = 'https://qa.jahia.com/artifacts-ci/delete-on-2027-01-16_Jahia_jcontent_123_1/'

test('the note gives the address of a collected file', () => {
  assert.match(collectNote(URL), /`https:\/\/qa\.jahia\.com\/artifacts-ci\/delete-on-2027-01-16_Jahia_jcontent_123_1\/issue-agent-logs\/collected\/<path>`/)
})

test('a URL without its trailing slash gives the same address', () => {
  assert.equal(collectNote(URL.slice(0, -1)), collectNote(URL))
})

test('the note asks to show three captures at most, the others collapsed', () => {
  assert.match(collectNote(URL), /three captures at most/)
  assert.match(collectNote(URL), /in a collapsed section/)
  assert.match(collectNote(URL), /`--attach <file>` on the\s+`jahia-issue-agent` command/)
})

test('the note links the other captures, never as an image', () => {
  assert.match(collectNote(URL), /link each other capture by that address/)
  assert.match(collectNote(URL), /never an image tag/)
})

test('with no address, the note names each capture by its path', () => {
  const note = collectNote('')
  assert.match(note, /name each one by its path under `collected\/`/)
  assert.match(note, /`--attach <file>` on the\s+`jahia-issue-agent` command/)
  assert.doesNotMatch(note, /qa\.jahia\.com/)
})

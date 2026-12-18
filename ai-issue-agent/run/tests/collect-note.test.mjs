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

test('the note asks for the most relevant capture first, each with what it shows', () => {
  assert.match(collectNote(URL), /most relevant capture first/)
  assert.match(collectNote(URL), /never an image tag/)
})

test('with no address, the note names each capture by its path', () => {
  const note = collectNote('')
  assert.match(note, /name each one by its path under `collected\/`/)
  assert.doesNotMatch(note, /qa\.jahia\.com/)
})

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const action = readFileSync(new URL('../action.yml', import.meta.url), 'utf8')

// YAML: '' in a single-quoted string stands for one quote.
const readDefault = (name) => {
  const match = action.match(new RegExp(`\\n  ${name}:\\n(?:    .*\\n)*?    default: '((?:[^']|'')*)'`))
  return match[1].replaceAll("''", "'")
}

test('claude_code_allowed_tools allows the commit tool of cortex by its old and its new name', () => {
  const rules = readDefault('claude_code_allowed_tools').split(',')
  for (const rule of ['Bash(jahia-pr:*)', 'Bash(tools/jahia-pr/bin/jahia-pr:*)', 'Bash(cortex-pr:*)']) {
    assert.ok(rules.includes(rule), rule)
  }
  assert.ok(!rules.some((rule) => rule.startsWith('Bash(tools/cortex-pr/')))
})

test('claude_code_allowed_tools allows the verbs of a worktree under cortex-workspace, one by one', () => {
  const rules = readDefault('claude_code_allowed_tools').split(',')
  assert.deepEqual(
    rules.filter((rule) => rule.includes('cortex-workspace')),
    ['acquire', 'current', 'release', 'list-worktrees'].map((verb) => `Bash(cortex-workspace ${verb}:*)`),
  )
  for (const verb of ['acquire', 'current', 'release', 'list']) {
    assert.ok(rules.includes(`Bash(cortex-sources ${verb}:*)`), verb)
  }
})

for (const name of ['claude_code_allowed_tools', 'claude_code_disallowed_tools']) {
  const value = readDefault(name)
  const rules = value.split(',')
  const old = [...value.matchAll(/Bash\(tools\/([a-z0-9-]+)\/bin\/\1([^)]*)\)/g)]

  test(`each rule of ${name} on an old tool path has the same rule on the command name`, () => {
    assert.ok(old.length > 0)
    for (const [, tool, rest] of old) assert.ok(rules.includes(`Bash(${tool}${rest})`), `Bash(${tool}${rest})`)
  })

  test(`each rule of ${name} on the command name of a cortex tool keeps its rule on the old path`, () => {
    const tools = new Set(old.map(([, tool]) => tool))
    for (const rule of rules) {
      const [, tool, rest] = rule.match(/^Bash\(([a-z0-9-]+)([ :)].*)$/) ?? []
      if (tools.has(tool)) assert.ok(rules.includes(`Bash(tools/${tool}/bin/${tool}${rest}`), rule)
    }
  })
}

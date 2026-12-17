import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const action = readFileSync(new URL('../action.yml', import.meta.url), 'utf8')

// The default of an input, a YAML string in single quotes, where '' stands for one quote.
const readDefault = (name) => {
  const match = action.match(new RegExp(`\\n  ${name}:\\n(?:    .*\\n)*?    default: '((?:[^']|'')*)'`))
  return match[1].replaceAll("''", "'")
}

for (const name of ['allowed_tools', 'disallowed_tools']) {
  test(`each rule of ${name} on an old tool path has the same rule on the command name`, () => {
    const value = readDefault(name)
    const rules = value.split(',')
    const old = [...value.matchAll(/Bash\(tools\/([a-z0-9-]+)\/bin\/\1([^)]*)\)/g)]
    assert.ok(old.length > 0)
    for (const [, tool, rest] of old) assert.ok(rules.includes(`Bash(${tool}${rest})`), `Bash(${tool}${rest})`)
  })
}

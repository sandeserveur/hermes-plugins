import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

function extract(file, name) {
  const source = readFileSync(new URL(`../${file}`, import.meta.url), 'utf8')
  const match = source.match(new RegExp(`function ${name}\\([^]*?\\n}\\n`))
  assert.ok(match, `${name} not found in ${file}`)
  return new Function(`${match[0]}; return ${name}`)()
}

const until = extract('quotas/desktop/plugin.js', 'until')
const duration = extract('team/desktop/plugin.js', 'duration')
const now = Date.parse('2026-01-01T00:00:00Z')
const at = seconds => new Date(now + seconds * 1000).toISOString()

test('until never shows 60 minutes or 24 hours', () => {
  assert.equal(until(at(3599), 'd', now), '1 h 00')
  assert.equal(until(at(7170), 'd', now), '2 h 00')
  assert.equal(until(at(86399), 'j', now), '1 j 0 h')
  assert.equal(until(at(2 * 86400 - 60), 'j', now), '2 j 0 h')
  assert.equal(until(at(90 * 60 + 20), 'd', now), '1 h 30')
  assert.equal(until(at(59), 'd', now), '1 min')
})

test('until handles missing and invalid dates', () => {
  assert.equal(until(null, 'd', now), '—')
  assert.equal(until('not a date', 'd', now), '—')
  assert.equal(until(at(-100), 'd', now), '0 min')
})

test('duration uses the translated day unit', () => {
  assert.equal(duration(3 * 86400 + 5, 'j'), '3 j')
  assert.equal(duration(3 * 86400, 'd'), '3 d')
  assert.equal(duration(125, 'j'), '2 min')
  assert.equal(duration(7200, 'j'), '2 h')
  assert.equal(duration(-5, 'j'), '0 s')
  assert.equal(duration(undefined, 'j'), '0 s')
})

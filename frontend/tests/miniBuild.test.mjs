import { URL } from 'node:url'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import test from 'node:test'
import { gzipSync } from 'node:zlib'

const build = new URL('../dist/', import.meta.url)
test('Mini App has a separate, bounded initial bundle', {
  skip: existsSync(new URL('mini.html', build)) ? false : 'Run npm run build first',
}, () => {
  const html = readFileSync(new URL('mini.html', build), 'utf8')
  const initial = [...html.matchAll(/(?:href|src)="\/(assets\/[^"]+\.js)"/g)].map(m => m[1])
  assert.ok(initial.some(file => file.startsWith('assets/mini-')))
  assert.ok(html.includes('https://telegram.org/js/telegram-web-app.js'))
  assert.ok(!readFileSync(new URL('index.html', build), 'utf8').includes('telegram-web-app.js'))
  let bytes = 0
  for (const file of new Set(initial)) {
    assert.doesNotMatch(file, /StaffPortal|Analytics|leaflet|Library|pdf|Voice/)
    bytes += gzipSync(readFileSync(new URL(file, build))).length
  }
  assert.ok(bytes <= 180_000, 'Initial Mini App JavaScript exceeds 180 kB gzip')
})

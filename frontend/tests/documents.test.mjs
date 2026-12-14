import assert from 'node:assert/strict'
import test from 'node:test'
import { csvCell } from '../src/staff/csv.ts'
import { lineText } from '../src/staff/pdfText.ts'

test('isolate spreadsheet formulas and escape quotes without losing Arabic', () => {
  assert.equal(csvCell('  =SUM(1)'), '"\'  =SUM(1)"')
  assert.equal(csvCell('\t@unsafe'), '"\' @unsafe"')
  assert.equal(csvCell('الطرق، "المياه"'), '"الطرق، ""المياه"""')
})

test('reverse visual-order Arabic glyphs before expanding a ligature', () => {
  const run = ['غ', 'ﻼ', 'ﺒ', 'ﻟ', 'ا', ' ', 'ﺺ', 'ﺨ', 'ﻠ', 'ﻣ'].map((str, index) => ({
    str,
    dir: str === ' ' ? 'ltr' : 'rtl',
    transform: [1, 0, 0, 1, index * 6],
    height: 12,
    width: 6,
  }))
  assert.equal(lineText(run).normalize('NFKC'), 'ملخص البلاغ')
  assert.equal(lineText(run.reverse()).normalize('NFKC'), 'ملخص البلاغ')
  assert.equal(lineText([{ ...run[0], str: 'Page 12', dir: 'ltr' }]), 'Page 12')
})

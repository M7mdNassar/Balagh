export type Fragment = {
  str: string
  dir: string
  transform: number[]
  width: number
  height: number
  hasEOL: boolean
}

// PDF.js orders text within each fragment. Some producers emit a sequence of
// single Arabic glyphs in left-to-right paint order, including ligatures.
// Reverse fragments only, before expanding presentation forms with NFKC.
export function lineText(items: Fragment[]) {
  let line = ''
  for (let i = 0; i < items.length; ) {
    const first = items[i]
    const arabic = (item: Fragment) =>
      item.dir === 'rtl' && /\p{Script=Arabic}/u.test(item.str) && /\p{L}/u.test(item.str)
    if (!arabic(first)) {
      line += first.str
      i++
      continue
    }
    let end = i + 1
    while (end < items.length && (arabic(items[end]) || /^\s*$/.test(items[end].str))) end++
    while (end > i + 1 && !items[end - 1].str.trim()) end--
    const run = items.slice(i, end)
    if (run.at(-1)!.transform[4] > first.transform[4]) run.reverse()
    for (let k = 0; k < run.length; k++) {
      const item = run[k],
        prev = run[k - 1]
      if (prev && item.str.trim() && prev.str.trim()) {
        const distance = Math.max(
          item.transform[4] - (prev.transform[4] + prev.width),
          prev.transform[4] - (item.transform[4] + item.width),
        )
        if (distance > item.height * 0.16) line += ' '
      }
      line += item.str
    }
    i = end
  }
  return line
}

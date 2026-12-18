// Only render a small presentation vocabulary. Navigation always comes from
// the authenticated response's source records, never from generated text.
function inline(text: string) {
  return text
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .split(/(\*\*[^*]+\*\*|__[^_]+__|\x60[^\x60]+\x60|\*[^*]+\*)/g)
    .map((run, i) => {
      if (i % 2 === 0) return run.replace(/\*\*|__|\x60/g, '')
      const size = run.startsWith('**') || run.startsWith('__') ? 2 : 1
      return <strong key={i}>{run.slice(size, -size)}</strong>
    })
}

const marker = /^(?:[-*+•]|\d+[.)]|[٠-٩]+[.)])\s+/
const warning = /^(?:تنبيه|تحذير|احتياط|warning|caution)(?:\s|[:：]|$)/i

export default function Guidance({ text }: { text: string }) {
  if (!text) return null
  const lines = text.split(/\r?\n/).map((line) => line.trim())
  const blocks = []
  for (let i = 0; i < lines.length;) {
    const key = i
    const line = lines[i++]
    if (!line || /^\x60{3}/.test(line) || /^[-*_]{3,}$/.test(line)) continue
    if (marker.test(line)) {
      const List = /^[\d٠-٩]/.test(line) ? 'ol' : 'ul'
      const items = [line]
      while (i < lines.length && marker.test(lines[i]) && /^[\d٠-٩]/.test(lines[i]) === (List === 'ol')) {
        items.push(lines[i++])
      }
      blocks.push(<List key={key} dir="auto">
        {items.map((item, j) => <li key={j}>{inline(item.replace(marker, ''))}</li>)}
      </List>)
      continue
    }
    const Block = /^#{1,6}\s/.test(line) ? 'h4' : 'p'
    const content = line.replace(/^(?:#{1,6}\s+|>\s*)/, '')
    const caution = warning.test(content.replace(/[*_]/g, ''))
    blocks.push(<Block key={key} dir="auto" className={caution ? 'guidance-warning' : undefined}>
      {inline(content)}
    </Block>)
  }
  return <div className="guidance">{blocks}</div>
}

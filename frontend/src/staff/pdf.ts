import { lineText, type Fragment } from './pdfText'
import { getDocument, GlobalWorkerOptions } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
GlobalWorkerOptions.workerSrc = workerUrl

// Text only, from bytes. No viewer, scripts, rendered pages or uploaded originals.
export async function extractPdf(file: File): Promise<string> {
  if (file.size > 5 * 1024 * 1024 || (file.type && file.type !== 'application/pdf')) throw Error()
  const bytes = new Uint8Array(await file.arrayBuffer())
  const decode = new TextDecoder()
  if (
    !decode.decode(bytes.slice(0, 8)).startsWith('%PDF-') ||
    !decode.decode(bytes.slice(-1024)).trimEnd().endsWith('%%EOF')
  )
    throw Error()
  const task = getDocument({
    data: bytes,
    stopAtErrors: true,
    disableFontFace: true,
    useWasm: false,
    useWorkerFetch: false,
    maxImageSize: 0,
  })
  const timer = setTimeout(() => {
    void task.destroy()
  }, 15000)
  try {
    const pdf = await task.promise
    if (!pdf.numPages || pdf.numPages > 40) throw Error()
    let output = ''
    for (let n = 1; n <= pdf.numPages; n++) {
      const page = await pdf.getPage(n)
      const reader = page.streamTextContent().getReader()
      let body = ''
      let line: Fragment[] = []
      let size = 0
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        for (const item of value.items) {
          if (!('str' in item)) continue
          size += Math.max(1, item.str.length)
          if (size + output.length > 32000) throw Error()
          line.push(item)
          if (item.hasEOL) {
            body += lineText(line) + '\n'
            line = []
          }
        }
      }
      body += lineText(line)
      page.cleanup()
      body = body
        .normalize('NFKC')
        .trim()
        .replace(/[ \t]+/g, ' ')
        .replace(/^#+/gm, '')
      const letters = body.match(/\p{L}/gu) ?? []
      if (
        body.includes('\0') ||
        letters.length < 12 ||
        !/\p{L}{3}/u.test(body) ||
        letters.length < body.length * 0.25 ||
        /[\p{Co}\uFFFD\u202A-\u202E]/u.test(body)
      )
        throw Error()
      output += `# صفحة / Page ${n}\n${body}\n\n`
      if (output.length > 32000) throw Error()
    }
    return output.trim()
  } finally {
    clearTimeout(timer)
    await task.destroy()
  }
}

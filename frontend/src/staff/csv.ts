export function csvCell(value: unknown) {
  const raw = String(value ?? '').replace(/[\r\n\t]/g, ' ')
  return '"' + (/^[\s\uFEFF]*[=+@-]/.test(raw) ? "'" : '') + raw.replaceAll('"', '""') + '"'
}

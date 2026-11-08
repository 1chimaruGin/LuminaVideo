/** An Explainer's fact sheet as rows to change or drop, and its sources by name (`ExplainerSteps`). */

export type Row = { tag: string; text: string }
export type Sheet = { rows: Row[]; never: string[]; rest: string[] }

/** The fact sheet as rows: "- Tag: what is true", and "Never say: …" lines. */
export function parse(sheet: string): Sheet {
  const out: Sheet = { rows: [], never: [], rest: [] }
  for (const raw of sheet.split('\n')) {
    const line = raw.trim()
    if (!line) continue
    if (/^never say:/i.test(line)) out.never.push(line.replace(/^never say:\s*/i, ''))
    else if (line.startsWith('- ')) {
      const body = line.slice(2)
      const m = /^([^:]{1,32}):\s+(.*)$/.exec(body)
      const text = m ? m[2]! : body
      out.rows.push({ tag: m ? m[1]! : '', text: text.charAt(0).toUpperCase() + text.slice(1) })
    } else out.rest.push(line)
  }
  return out
}

export function print(s: Sheet): string {
  const rows = s.rows
    .filter((r) => r.text.trim())
    .map((r) => `- ${r.tag ? `${r.tag}: ` : ''}${r.text.trim()}`)
  return [[...rows, ...s.rest].join('\n'), s.never.map((n) => `Never say: ${n}`).join('\n')]
    .filter(Boolean)
    .join('\n\n')
}

/** "nih.gov" from a page's address; an older episode's source is already just the site. */
export function site(source: string): string {
  try {
    return new URL(source).hostname.replace(/^www\./, '')
  } catch {
    return source
  }
}

/** A readable name for a page from its address: "pockets-full-history" → "Pockets full history". */
export function pageName(source: string): string | null {
  try {
    const u = new URL(source)
    const parts = u.pathname.split('/').filter(Boolean).reverse()
    for (const part of parts) {
      const pdf = /\.pdf$/i.test(part)
      const words = decodeURIComponent(part)
        .replace(/\.[a-z]{2,4}$/i, '')
        .split(/[-_]+/)
        .filter((w) => w && !/^\d+$/.test(w))
      if (words.length < 2 && !(words.length === 1 && u.hostname.includes('wikipedia'))) continue
      const name = words.join(' ').replace(/^lvc /i, '')
      return `${name.charAt(0).toUpperCase()}${name.slice(1)}${pdf ? ' (PDF)' : ''}`
    }
  } catch {
    // An older episode's source is just the site.
  }
  return null
}

/**
 * @names in what a creator writes (`@kichi`): the one being typed, the ones written whole, and
 * the text as the writer reads it, each @name as the character's name. An @name ends at a space,
 * punctuation or another @; Burmese, Thai and the rest keep their marks inside it.
 */

/** An @name starts a word and ends at a space, punctuation or another @. */
const AT = /(?<!\S)@([^\s@,.!?;:'"()[\]{}<>/\\。、，！？]+)/gu

/** The @name being typed just before the caret, if one is: what is typed of it, and where. */
export function typing(text: string, caret: number): { from: number; q: string } | null {
  const m = /(^|\s)@([^\s@,.!?;:'"()[\]{}<>/\\。、，！？]*)$/u.exec(text.slice(0, caret))
  return m ? { from: caret - m[2]!.length - 1, q: m[2]! } : null
}

/** The @names in a text that are Library characters', in the order written, once each. */
export function mentioned<T extends { handle?: string | null }>(text: string, people: T[]): T[] {
  const out: T[] = []
  for (const m of text.matchAll(AT)) {
    const h = m[1]!.toLowerCase()
    const x = people.find((p) => p.handle?.toLowerCase() === h)
    if (x && !out.includes(x)) out.push(x)
  }
  return out
}

/** The text as the writer reads it: each character's @name as their name. */
export function withNames(
  text: string,
  people: { handle?: string | null; name: string }[],
): string {
  return text.replace(AT, (all, h: string) => {
    const x = people.find((p) => p.handle?.toLowerCase() === h.toLowerCase())
    return x ? x.name : all
  })
}

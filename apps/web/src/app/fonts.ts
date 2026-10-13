/**
 * The renderer's faces, in the browser.
 *
 * Text layers are previewed in the fonts the export is drawn with — served by the API from the
 * same files — so a Burmese serif title wraps and sits here exactly as it will be burnt in.
 *
 * Registered rather than loaded: a `FontFace` added to `document.fonts` is fetched only when
 * a line actually needs one of its characters. Each face is given its script's range for the
 * same reason; without it, a single emoji falls through every face in the stack and pulls
 * forty megabytes of CJK to find out none of them has it.
 */
import type { FontsOut } from '@lumina/client'

import { API_BASE } from '../api/client'

type Language = FontsOut['languages'][number]

//: What a Latin face covers beyond its letters: spaces, digits, punctuation, quotes, dashes —
//: the characters every script borrows, which must not fall through to a CJK face.
const LATIN: [number, number][] = [
  [0x0020, 0x007e],
  [0x00a0, 0x024f],
  [0x2000, 0x206f],
]

let registered = false

function hex(n: number) {
  return `U+${n.toString(16).toUpperCase()}`
}

/** Add every served face to the page once, each limited to the characters it is for. */
export function registerFonts(data: FontsOut) {
  if (registered || typeof document === 'undefined' || !('fonts' in document)) return
  registered = true

  //: A family's range is the script of the languages that lead with it.
  const ranges = new Map<string, [number, number][]>()
  for (const lang of data.languages) {
    for (const stack of Object.values(lang.stacks)) {
      const head = stack[0]
      if (!head) continue
      //: A script's face covers its script and the Latin it carries — spaces, digits, quotes.
      //: The renderer uses a face's own space and quotes when it has them; restricting a
      //: Burmese face to Burmese made the preview take them from the Latin face instead, and
      //: different space widths moved where a balanced line broke. Widening the range costs
      //: nothing: a face is only fetched when a line needs a character the faces before it
      //: in the stack do not have.
      const own =
        lang.code === 'en' ? LATIN : [...(lang.ranges as [number, number][]), ...LATIN]
      ranges.set(head, [...(ranges.get(head) ?? []), ...own])
    }
  }

  for (const face of data.faces) {
    const range = ranges.get(face.family)
    const font = new FontFace(face.family, `url(${API_BASE}${face.url})`, {
      weight: String(face.weight),
      display: 'swap',
      ...(range
        ? { unicodeRange: range.map(([a, b]) => `${hex(a)}-${b.toString(16).toUpperCase()}`).join(', ') }
        : {}),
    })
    document.fonts.add(font)
  }
}

/**
 * Which language a line is written in, by counting its characters into each script's ranges.
 * The same idea as the server's `detect`, so a layer picks the family the renderer will.
 * Latin only wins when nothing else is there: a Burmese title with "PART" in it is Burmese.
 */
export function languageOf(text: string, languages: Language[], fallback: string): string {
  let best = ''
  let most = 0
  for (const lang of languages) {
    if (lang.code === 'en') continue
    let count = 0
    for (const ch of text) {
      const cp = ch.codePointAt(0) ?? 0
      if (lang.ranges.some(([a, b]) => cp >= a && cp <= b)) count++
    }
    if (count > most) {
      most = count
      best = lang.code
    }
  }
  if (best) return best
  return /[A-Za-z]/.test(text) ? 'en' : fallback
}

/** A family list as a CSS value. */
export function cssFamily(stack: string[]): string {
  return stack.map((f) => (f.includes(' ') ? `'${f}'` : f)).join(', ')
}

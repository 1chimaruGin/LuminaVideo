/**
 * What the start bar was given, and what can be made from it.
 *
 * The bar takes anything — a dropped file, a pasted link, a line, a page of script — and the
 * creator should not have to say which. A video can become four things, so it offers four; a
 * script becomes a narrated video; a short line is a topic, which is what a Series episode
 * starts from. No React here — the tests beside this pin it.
 */
export type Reading =
  | { kind: 'empty' }
  | { kind: 'video'; file: File }
  | { kind: 'picture'; file: File }
  | { kind: 'unknown-file'; file: File }
  | { kind: 'link'; url: string }
  | { kind: 'script'; text: string }
  | { kind: 'topic'; text: string }

/** A sentence's end in the languages Lumina speaks: Latin, Burmese, Thai-less, CJK. */
const ENDS = /[.!?။。！？]/g

export function readStart(text: string, file: File | null): Reading {
  if (file) {
    if (file.type.startsWith('video/')) return { kind: 'video', file }
    if (file.type.startsWith('image/')) return { kind: 'picture', file }
    return { kind: 'unknown-file', file }
  }
  const t = text.trim()
  if (!t) return { kind: 'empty' }
  if (/^https?:\/\/\S+$/i.test(t) || /^(www\.)?[\w-]+\.(com|be|tv|app|net|org)\/\S*$/i.test(t)) {
    return { kind: 'link', url: t }
  }
  //: A script is more than one sentence, or more than a line's worth; anything shorter is
  //: what a video is about, not what it says.
  const sentences = (t.match(ENDS) ?? []).length
  if (t.includes('\n') || sentences >= 2 || t.length >= 140) return { kind: 'script', text: t }
  return { kind: 'topic', text: t }
}

/** A video this long is offered for splitting into episodes first: `features/split/view.LONG_MS`. */
const LONG_MS = 20 * 60_000

/**
 * What a reading can be made into: task ids, best first. A video is offered for splitting
 * too — first when it is long (`lengthMs`, once the browser has read it), last otherwise.
 */
export function offersFor(reading: Reading, lengthMs: number | null = null): string[] {
  switch (reading.kind) {
    case 'video': {
      const tasks = ['subtitle_only', 'dub', 'recap', 'clip_long_video', 'series_like']
      return lengthMs !== null && lengthMs >= LONG_MS ? ['split', ...tasks] : [...tasks, 'split']
    }
    case 'picture':
    case 'script':
      return ['narrate']
    case 'topic':
      return ['explainer', 'series']
    default:
      return []
  }
}

/**
 * Editing a video by its transcript.
 *
 * Every heard word carries the moment it was said, on its upload's clock (`Scene.words`).
 * Deleting words from the transcript is then a question about the edit and nothing else: take
 * those stretches out of the clips that play them. The voice, the captions and the timeline
 * all follow, because they all place themselves from the clips — nothing is re-rendered and
 * nothing is spent.
 *
 * Kept free of React so the arithmetic can be read in one place, the way `placedOf` and its
 * neighbours keep the edit's arithmetic in one place in the editor.
 */
import type { ClipIn } from '@lumina/client'

import type { Scene } from './data'

/** One word as the editor sees it: where it was said, and whether that was measured. */
export type Spoken = {
  /** Stable within a project: the scene and the word's place in it. */
  id: string
  sceneId: string
  asset: string
  text: string
  startMs: number
  endMs: number
  /** False when the times are spread across the line rather than heard word by word. */
  timed: boolean
  /** "um", "uh"… — a word that says nothing. */
  filler: boolean
}

/** A stretch of one upload to take out of the edit. */
export type Span = {
  asset: string
  startMs: number
  endMs: number
  /** What it is known by in the clean-up, when not where it starts (`pauseKey`). */
  key?: string
}

/*
 * Hesitations, per language, as an engine writes them down. Lower-cased and stripped of
 * punctuation before matching. Only words that carry no meaning in any context: "like" and
 * "so" are often fillers and as often not, and cutting a meaningful word is worse than
 * leaving a filler in.
 *
 * Held to that. The lists had words that answer or point: "mhm", "mm", 嗯 and အင်း are
 * "yes"; 那个, あの and 그 are "that"; 저기 is "over there" or "excuse me"; 어 and อืม are
 * a casual "yeah" as often as a hesitation; "ah" begins "ah, I see". Removing fillers took
 * them out of what people said.
 */
const FILLERS: Record<string, ReadonlySet<string>> = {
  en: new Set(['um', 'umm', 'uh', 'uhh', 'uhm', 'erm', 'er', 'hmm']),
  my: new Set(['အဲ', 'အမ်', 'အာ']),
  th: new Set(['เอ่อ', 'อ่า']),
  ja: new Set(['えー', 'えっと', 'えーと', 'うーん']),
  ko: new Set(['음']),
  zh: new Set(['呃', '额']),
}

/*
 * The English spellings an engine writes in any language's transcript, when someone
 * hesitates in it: only the ones that are never a word or a syllable elsewhere. "er", "ah"
 * and "mm" were matched in every language too, where they can be one.
 */
const ANYWHERE: ReadonlySet<string> = new Set(['um', 'umm', 'uh', 'uhh', 'uhm', 'erm'])

const bare = (text: string) =>
  text
    .toLowerCase()
    .replace(/[\p{P}\p{S}]+/gu, '')
    .trim()

export function isFiller(text: string, language: string | null): boolean {
  const word = bare(text)
  if (!word) return false
  const list = FILLERS[language ?? ''] ?? FILLERS.en!
  return list.has(word) || ANYWHERE.has(word)
}

/** Scripts written without spaces between words: Thai, Lao, Myanmar, Khmer, kana and Han. */
export const UNSPACED =
  /[฀-໿က-႟ក-៿぀-ヿ㐀-鿿豈-﫿]/

/** One word splitter per language, made once: the words are worked out again after every edit. */
const SEGMENTERS = new Map<string, Intl.Segmenter | null>()

function segmenterFor(language: string | null): Intl.Segmenter | null {
  const key = language ?? ''
  if (!SEGMENTERS.has(key)) {
    let made: Intl.Segmenter | null = null
    if (typeof Intl.Segmenter === 'function') {
      try {
        made = new Intl.Segmenter(language ?? undefined, { granularity: 'word' })
      } catch {
        made = new Intl.Segmenter(undefined, { granularity: 'word' })
      }
    }
    SEGMENTERS.set(key, made)
  }
  return SEGMENTERS.get(key) ?? null
}

/**
 * A run of text as its words. Split at spaces, and — in the scripts that use none — at the
 * word breaks the browser knows for them: split at spaces alone, a Chinese or Burmese line was
 * one "word", so selecting a name to keep selected the whole sentence. Punctuation stays on
 * the word before it, so "行。" is one word rather than a word and a stop.
 */
export function wordsOf(text: string, language: string | null): string[] {
  const out: string[] = []
  for (const part of text.split(/\s+/).filter(Boolean)) {
    const segmenter = UNSPACED.test(part) ? segmenterFor(language) : null
    if (!segmenter) {
      out.push(part)
      continue
    }
    const start = out.length
    for (const { segment, isWordLike } of segmenter.segment(part)) {
      if (!isWordLike && out.length > start) out[out.length - 1] += segment
      else out.push(segment)
    }
  }
  return out
}

/** A timed stretch of text as its words, the stretch's time shared out by their lengths. */
function spread(text: string, startMs: number, endMs: number, language: string | null) {
  const parts = wordsOf(text, language)
  const weight = parts.reduce((n, p) => n + p.length + 1, 0) || 1
  let at = startMs
  return parts.map((part) => {
    const length = ((endMs - startMs) * (part.length + 1)) / weight
    const word = { text: part, startMs: Math.round(at), endMs: Math.round(at + length) }
    at += length
    return word
  })
}

/**
 * The words of every line, measured where the engine timed them and estimated where it did
 * not — spread across the line by length, which is close enough to cut a whole phrase and
 * honest about being a guess (`timed: false`). A timed stretch that is several words (the
 * engine times Chinese by phrase) is shared out the same way inside its own times.
 */
export function spokenWords(
  scenes: readonly Scene[],
  ownAsset: string | null,
  language: string | null,
): Spoken[] {
  const out: Spoken[] = []
  for (const scene of scenes) {
    const asset = scene.sourceAssetId ?? ownAsset
    if (scene.sourceStartMs == null || !asset) continue
    const lang = scene.spokenLanguage ?? language
    const timed = scene.words.length > 0
    const words = timed
      ? scene.words.flatMap(([text, startMs, endMs]) =>
          spread(text, startMs, Math.max(endMs, startMs + 40), lang),
        )
      : spread(scene.line, scene.sourceStartMs, scene.sourceStartMs + scene.durationMs, lang)
    words.forEach((w, i) =>
      out.push({
        id: `${scene.id}:${i}`,
        sceneId: scene.id,
        asset,
        text: w.text,
        startMs: w.startMs,
        endMs: Math.max(w.endMs, w.startMs + (timed ? 40 : 0)),
        timed,
        filler: isFiller(w.text, lang),
      }),
    )
  }
  return out
}

/** Whether a word still plays: its middle is inside some clip of its upload. */
export function kept(word: Spoken, clips: readonly ClipIn[]): boolean {
  const mid = (word.startMs + word.endMs) / 2
  return clips.some((c) => c.asset_id === word.asset && mid >= c.in_ms && mid < c.out_ms)
}

/**
 * The stretches to take out for a set of words.
 *
 * Neighbouring words go as one stretch, and each stretch runs on into the silence after it up
 * to the next word that stays — so cutting "um," leaves "So this is" rather than "So   this is"
 * with a gap where the um was. A word at the end of a line keeps a breath after it.
 */
export function spansFor(words: readonly Spoken[], cut: ReadonlySet<string>): Span[] {
  const out: Span[] = []
  const BREATH = 60
  for (let i = 0; i < words.length; i++) {
    const w = words[i]!
    if (!cut.has(w.id)) continue
    let j = i
    while (j + 1 < words.length && cut.has(words[j + 1]!.id) && words[j + 1]!.asset === w.asset) j++
    const last = words[j]!
    const next = words[j + 1]
    const sameRun = next && next.asset === w.asset && next.sceneId === last.sceneId
    const end = sameRun ? next.startMs : last.endMs + BREATH
    out.push({ asset: w.asset, startMs: w.startMs, endMs: Math.max(end, last.endMs) })
    i = j
  }
  return out
}

/**
 * Long silences between words, as stretches to take out — all but a short breath at each
 * side, so speech that had room keeps a little of it.
 */
export function pauses(words: readonly Spoken[], longerThanMs = 900, keepMs = 220): Span[] {
  const out: Span[] = []
  for (let i = 1; i < words.length; i++) {
    const a = words[i - 1]!
    const b = words[i]!
    if (a.asset !== b.asset || !a.timed || !b.timed) continue
    const gap = b.startMs - a.endMs
    if (gap > longerThanMs) out.push({ asset: a.asset, startMs: a.endMs + keepMs, endMs: b.startMs - keepMs })
  }
  return out
}

/** How a recap's dead air is found, by default: the creator moves both on the clean-up card. */
export const DEAD_AIR = { longerThanMs: 1500, keepMs: 200 }
export type DeadAirGap = typeof DEAD_AIR

/**
 * A recap's dead air: the silences in its voice longer than `longerThanMs`, less a breath of
 * `keepMs` at each side — after a line, so its last word is not clipped, and before the next.
 * Longer than a pause in speech (`pauses`) by default: a narrator who stops for a second is
 * taking a beat, and a recap with every beat cut runs on breathlessly.
 *
 * Each is known by where its silence starts (`key`), not where the cut does: the cut moves
 * with the breath, and a silence ticked to keep stays kept while the creator moves it.
 */
export function deadAir(silent: readonly Span[], { longerThanMs, keepMs }: DeadAirGap = DEAD_AIR): Span[] {
  return silent
    .filter((s) => s.endMs - s.startMs > Math.max(longerThanMs, 2 * keepMs))
    .map((s) => ({
      asset: s.asset,
      startMs: s.startMs + keepMs,
      endMs: s.endMs - keepMs,
      key: `${s.asset}:${s.startMs}`,
    }))
}

const MIN_CLIP_MS = 100
const newId = () => Math.random().toString(36).slice(2, 10)

/**
 * The edit with some stretches taken out. A clip a stretch falls inside becomes the parts on
 * either side of it; a clip it covers goes. Order is kept, so the video still runs in the
 * order it was cut — the gaps close up by themselves.
 */
export function without(clips: readonly ClipIn[], spans: readonly Span[]): ClipIn[] {
  let out: ClipIn[] = clips.map((c) => ({ id: c.id, asset_id: c.asset_id, in_ms: c.in_ms, out_ms: c.out_ms }))
  for (const span of spans) {
    const next: ClipIn[] = []
    for (const c of out) {
      if (c.asset_id !== span.asset || span.endMs <= c.in_ms || span.startMs >= c.out_ms) {
        next.push(c)
        continue
      }
      if (span.startMs - c.in_ms >= MIN_CLIP_MS) next.push({ ...c, out_ms: span.startMs })
      if (c.out_ms - span.endMs >= MIN_CLIP_MS)
        next.push({ ...c, id: span.startMs - c.in_ms >= MIN_CLIP_MS ? newId() : c.id, in_ms: span.endMs })
    }
    out = next
  }
  return out
}

/** How much shorter the video gets, in milliseconds, if these stretches go. */
export function savedMs(clips: readonly ClipIn[], spans: readonly Span[]): number {
  const length = (cs: readonly ClipIn[]) => cs.reduce((n, c) => n + c.out_ms - c.in_ms, 0)
  return length(clips) - length(without(clips, spans))
}

const flat = (t: string) => t.replace(/\s+/g, ' ').trim()

/**
 * The captions a cut rewrites, as `[scene, text]`: each with the words it now plays (`edits`),
 * and as it read before (`undo`).
 *
 * A caption that says exactly what was said loses the words cut from the video, as it would in
 * any editor that edits by the transcript. Only then: a caption in another language
 * (`sameLanguage` false), or one the creator has reworded, is theirs, and is left as they wrote
 * it. Only words the engine timed, too — estimated words are spread across the line's own
 * text, so rewriting that text would move every estimate and the next cut would land
 * elsewhere. A cut that would leave a line with no words leaves its caption alone.
 */
export function captionsAfter(
  scenes: readonly { id: string; line: string }[],
  words: readonly Spoken[],
  clips: readonly ClipIn[],
  next: readonly ClipIn[],
  sameLanguage: boolean,
): { edits: [string, string][]; undo: [string, string][] } {
  const edits: [string, string][] = []
  const undo: [string, string][] = []
  if (!sameLanguage) return { edits, undo }
  for (const scene of scenes) {
    const ws = words.filter((w) => w.sceneId === scene.id)
    if (!ws.length || ws.some((w) => !w.timed)) continue
    const before = ws.filter((w) => kept(w, clips))
    const after = ws.filter((w) => kept(w, next))
    if (after.length === before.length || !after.length) continue
    const join = /\s/.test(scene.line) ? ' ' : ''
    if (flat(scene.line) !== flat(before.map((w) => w.text).join(join))) continue
    edits.push([scene.id, after.map((w) => w.text).join(join)])
    undo.push([scene.id, scene.line])
  }
  return { edits, undo }
}

/**
 * A long pause's key, for keeping it out of the clean-up: where it begins, which stays put while
 * the words do. A filler's is its word's id.
 */
export const pauseKey = (p: Span) => p.key ?? `${p.asset}:${p.startMs}`

/**
 * What the clean-up finds, and what its Remove would take out.
 *
 * Every hesitation still playing, and the long silences between words still in the edit,
 * trimmed to a breath — less the ones the creator ticked to keep (`keep`, by `pauseKey` or
 * word id).
 *
 * On a recap (`recap`: where its voice is silent inside its lines, from the server) the film's
 * own words are not what is heard: the recap's voice replaces them, so their fillers are not
 * heard and the pauses between them are the picture — removing those cut minutes of the film.
 * What is dead air there is where the *voice* stops before its next line, so those are the
 * pauses: the long ones, trimmed to a breath (`deadAir`, by `gap`).
 */
export function cleanupOf(
  words: readonly Spoken[],
  cut: ReadonlySet<string>,
  clips: readonly ClipIn[] | null,
  recap: readonly Span[] | null,
  keep: ReadonlySet<string>,
  gap: DeadAirGap = DEAD_AIR,
) {
  const foundFillers = recap ? [] : words.filter((w) => w.filler && !cut.has(w.id))
  const quietNow = recap ? deadAir(recap, gap) : pauses(words.filter((w) => !cut.has(w.id)))
  const foundPauses = clips
    ? quietNow.filter((p) => clips.some((c) => c.asset_id === p.asset && p.startMs < c.out_ms && p.endMs > c.in_ms))
    : []
  const fillers = foundFillers.filter((w) => !keep.has(w.id))
  const quiet = foundPauses.filter((p) => !keep.has(pauseKey(p)))
  return {
    foundFillers,
    foundPauses,
    fillers,
    pauses: quiet,
    spans: [...spansFor(words, new Set(fillers.map((w) => w.id))), ...quiet],
  }
}

/**
 * Each filler and long pause found, where it plays in the finished video (`at`; null where the
 * edit no longer plays it), in order — a count alone said how much would go and not what: an
 * "um" worth keeping could not be found before Remove, nor left out of it.
 */
export function cleanupMarks(
  fillers: readonly Spoken[],
  quiet: readonly Span[],
  at: (asset: string, startMs: number, endMs: number) => number | null,
): { key: string; ms: number; what: string }[] {
  const out: { key: string; ms: number; what: string }[] = []
  for (const w of fillers) {
    const ms = at(w.asset, w.startMs, w.endMs)
    if (ms != null) out.push({ key: w.id, ms, what: `“${w.text}”` })
  }
  for (const p of quiet) {
    const ms = at(p.asset, p.startMs, p.endMs)
    if (ms != null) out.push({ key: pauseKey(p), ms, what: `pause ${((p.endMs - p.startMs) / 1000).toFixed(1)} s` })
  }
  return out.sort((a, b) => a.ms - b.ms)
}

/** What the clean-up says it did: "Removed 3 fillers and 1 long pause · 2.4 s". */
export function cleanupNote(fillers: number, quiet: number, ms: number): string {
  const parts = [
    fillers ? `${fillers} ${fillers === 1 ? 'filler' : 'fillers'}` : '',
    quiet ? `${quiet} long ${quiet === 1 ? 'pause' : 'pauses'}` : '',
  ].filter(Boolean)
  return `Removed ${parts.join(' and ')} · ${(ms / 1000).toFixed(1)} s`
}

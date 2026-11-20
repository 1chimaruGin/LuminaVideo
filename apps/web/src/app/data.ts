/**
 * Static catalogues and shared types.
 *
 * What lives here is everything the app knows without asking the server: the funnel's shape,
 * the caption styles and aspect ratios on offer, the beat specification, and per-language
 * reading speeds. The live view model is in ./live.ts — anything the server owns belongs
 * there, not here.
 *
 * `Scene` mirrors the backend's domain (services/lumina/src/lumina/domain/plan.py): a scene
 * carries its own status and its own assets, so finishing one never disturbs another.
 */
import type { TariffOut } from '@lumina/client'

export const UPGRADE_COST = 15

/** Generate (explainers, stories, photo to video) is paused: its entry points are hidden and the
 * server refuses its requests until it is turned back on. */
export const GENERATE_PAUSED = true
export const MONTHLY_CREDITS = 200

export type SceneStatus = 'preview' | 'final'

export type Scene = {
  /** The server's scene id. A uuid, and opaque — never index into the array with it. */
  id: string
  line: string
  caption: string
  /** Formatted for display. Never parsed back — read `durationMs` for arithmetic. */
  time: string
  durationMs: number
  /** Whether narration has been attached. `voice` is a whole-plan stage, not a per-scene one. */
  hasVoice: boolean
  /** The voice track this line is spoken in — a dub's, one per upload. Null: not voiced. */
  voAssetId: string | null
  /**
   * Where this scene sits inside the project's source video, for the lanes that keep footage.
   * Null when the scene's picture is generated — there is no source to point into.
   */
  sourceStartMs: number | null
  /** Which upload `sourceStartMs` is in. Null: the project's own. */
  sourceAssetId: string | null
  /**
   * The words as they were said, each `[text, startMs, endMs]` on the upload's clock — what
   * the editor cuts the video by. Empty when the line was not heard word by word (read from a
   * file, written, or made before words were kept); the editor then estimates them.
   */
  words: readonly (readonly [string, number, number])[]
  /** The same line in the other burnt-in languages, keyed by BCP-47 tag. */
  translations: Record<string, string>
  /**
   * Which language this line is in, which is not always the project's source language.
   *
   * A file can change language part way through — Japanese speech under an English song —
   * and `sourceLanguage` is then only the commonest answer, not the answer for every row.
   */
  spokenLanguage: string | null
  media: string
  /** The beat's picture as a plain URL, or null while it has none. */
  pictureUrl: string | null
  /** True when that picture is a clip: it has to be played, not drawn. */
  pictureIsClip: boolean
  /** The still under a finished clip — the picture the editor's changes start from. */
  stillUrl: string | null
  /**
   * The picture before the last change made in the editor, while the creator has yet to keep
   * it or put this back; `magic` names that change (`restyle:anime`, `talk`).
   */
  beforeUrl: string | null
  magic: string | null
  status: SceneStatus
  selected: boolean
  busy: boolean
  /** The picture did not finish; `error` says why, in the server's words, when it said. */
  failed: boolean
  error: string | null
  loaded: boolean
  /** The image prompt. Editable, because "regenerate" without changing anything is a coin flip. */
  prompt: string
  /** The tier it is made at — what a new take of it is priced by. */
  tier?: string
  /** Voice direction for this line: pace, and which words to lean on. */
  pace: number
  emphasis: string[]
}

/**
 * How small and large captions and text layers can be set: 5 to 32, where 12 is the base
 * size (1×). One range for both — they are the same kind of thing, words on
 * the video, and set side by side in the same Format menu. Kept to three decimals, so 5 and
 * 32 come back as 5 and 32 rather than 4.99 and 32.01.
 */
export const SIZE_STEPS = 12
export const SIZE_MIN = 5 / SIZE_STEPS
export const SIZE_MAX = 32 / SIZE_STEPS
export function clampSize(size: number): number {
  return Math.round(Math.min(SIZE_MAX, Math.max(SIZE_MIN, size)) * 1000) / 1000
}

/**
 * Every shape a video can be exported in, in the ratio menu's order and groups: the
 * footage's own shape, then the wide ones, then the tall ones. Mirrors `ffmpeg.SHAPES`.
 *
 * `ratio` is width over height; null for "original", whose ratio is the footage's own and is
 * only known once the video (or the server's caption layout) says what it is. `w`/`h` draw
 * the little shape icon. `post` names the export for the three shapes people know by where
 * they post them — "Export the TikTok video" says more than "Export the 9:16 video".
 */
export type ShapeInfo = {
  id: string
  name: string
  where: string
  ratio: number | null
  group: 0 | 1 | 2
  w: number
  h: number
  post?: string
}

export const SHAPES: ShapeInfo[] = [
  {
    id: 'original',
    name: 'Original aspect ratio',
    where: 'As it was filmed',
    ratio: null,
    group: 0,
    w: 22,
    h: 22,
  },
  {
    id: '16:9',
    name: '16:9',
    where: 'YouTube, X, Telegram',
    ratio: 16 / 9,
    group: 1,
    w: 30,
    h: 17,
    post: 'YouTube',
  },
  { id: '4:3', name: '4:3', where: 'LinkedIn, Facebook', ratio: 4 / 3, group: 1, w: 26, h: 20 },
  { id: '2:1', name: '2:1', where: 'Cinematic', ratio: 2, group: 1, w: 30, h: 15 },
  {
    id: '9:16',
    name: '9:16',
    where: 'TikTok, Reels, Shorts',
    ratio: 9 / 16,
    group: 2,
    w: 17,
    h: 30,
    post: 'TikTok',
  },
  {
    id: '1:1',
    name: '1:1',
    where: 'Instagram posts',
    ratio: 1,
    group: 2,
    w: 22,
    h: 22,
    post: 'Instagram',
  },
  { id: '3:4', name: '3:4', where: 'Instagram portrait', ratio: 3 / 4, group: 2, w: 20, h: 26 },
]

export const shapeOf = (id: string): ShapeInfo => SHAPES.find((x) => x.id === id) ?? SHAPES[1]!

/**
 * "9:16", "4:3", "original-shape" — what goes in "Export the … video".
 *
 * The ratio, not the platform: "the TikTok video" said where one app wants it, when the same
 * file goes to Reels and Shorts too, and the creator picked a ratio, not an app.
 */
export const shapeWord = (id: string): string =>
  id === 'original' ? 'original-shape' : shapeOf(id).name

//: The same three packs the landing page sells, at the same prices. The two had drifted —
//: 200 for $6 here against 1,000 for $10 there — and a creator who reads both decides the
//: product does not know its own prices.
export const PACKS = [
  { credits: 1000, price: '$10', best: false },
  { credits: 5000, price: '$45', best: true },
  { credits: 20000, price: '$160', best: false },
]

export type Recipe = {
  id: string
  name: string
  blurb: string
  needs: string
  credits: number
  competes: string
}

export const RECIPES: Recipe[] = [
  {
    id: 'subtitle_only',
    name: 'Subtitle',
    blurb: 'Animated captions on a video you already have.',
    needs: 'A finished video',
    credits: 1,
    competes: 'Submagic',
  },
  {
    id: 'dub',
    name: 'Dub',
    blurb: 'Your video, speaking another language.',
    needs: 'A finished video',
    credits: 3,
    competes: 'HeyGen',
  },
  {
    id: 'narrate',
    name: 'Narrate',
    blurb: 'Your script, spoken over footage you pick.',
    needs: 'A script and a video',
    credits: 3,
    competes: 'Pictory',
  },
  {
    id: 'recap',
    name: 'Recap',
    blurb: 'A recap spoken over your whole video, in any language.',
    needs: 'A finished video',
    credits: 3,
    competes: 'the faceless-channel stack',
  },
  {
    id: 'clip_long_video',
    name: 'Clip video',
    blurb: 'Find the moments worth posting in a long video.',
    needs: 'A long video',
    credits: 2,
    competes: 'Opus Clip',
  },
  {
    id: 'explainer',
    name: 'Generate video',
    blurb: 'From an image, a link, or just describe it.',
    needs: 'A link or an idea',
    credits: 4,
    competes: 'Pictory',
  },
]

/* ---------------------------------------------------------------- script */

export type BeatKind = 'hook' | 'setup' | 'turn' | 'payoff' | 'cta'

export type Beat = {
  /** The scene this beat is the script line of, when it came from a plan. */
  sceneId?: string
  id: number
  kind: BeatKind
  text: string
}

/** What each beat is for, and how long it should run. */
export const BEAT_SPEC: Record<BeatKind, { label: string; note: string; targetMs: number }> = {
  hook: {
    label: 'Hook',
    note: '71% of viewers decide here. Lead with the surprise, not the setup.',
    targetMs: 3000,
  },
  setup: {
    label: 'Setup',
    note: 'One sentence of context. No more.',
    targetMs: 5000,
  },
  turn: {
    label: 'Turn',
    note: 'One idea per beat. Cut when it lands.',
    targetMs: 7000,
  },
  payoff: {
    label: 'Payoff',
    note: 'The thing they will repeat to someone else.',
    targetMs: 5000,
  },
  cta: { label: 'CTA', note: 'One action, stated plainly.', targetMs: 4000 },
}

/**
 * Reading speed, characters per second.
 *
 * Mirrors `typography.cps` in the backend LanguagePack, which exists because reading speed
 * varies about threefold between languages. Used here in reverse: to tell the writer whether
 * a beat is over length *before* anything is generated at the wrong pace.
 */
export const CPS: Record<string, number> = {
  en: 17,
  my: 9.5,
  ja: 8,
  ko: 9,
  zh: 6.5,
  th: 10,
}

export function speakMs(text: string, lang = 'en'): number {
  const cps = CPS[lang] ?? 17
  return Math.round((text.trim().length / cps) * 1000)
}

export type Destination = {
  id: string
  name: string
  ideal: [number, number]
  limit: number
}

export const DESTINATIONS: Destination[] = [
  {
    id: 'tiktok',
    name: 'TikTok',
    ideal: [300, 1200],
    limit: 4000,
  },
  {
    id: 'reels',
    name: 'Instagram Reels',
    ideal: [100, 300],
    limit: 2200,
  },
  {
    id: 'shorts',
    name: 'YouTube Shorts',
    ideal: [150, 500],
    limit: 5000,
  },
]

export type Screen =
  | 'home'
  | 'start'
  | 'recipe'
  | 'script'
  | 'board'
  | 'preview'
  | 'scene'
  | 'clips'
  | 'captions'
  | 'deliver'
  | 'projects'
  | 'identity'
  | 'credits'
  | 'voice'
  | 'voices'
  | 'auth'
  | 'profile'
  | 'library'
  | 'series'
  | 'generate'
  | 'split'
  | 'combine'

/**
 * The funnel. Progress through these is the app's only navigation.
 *
 * Script sits between the plan and the storyboard deliberately: it is the cheapest place to
 * fix pacing, and every downstream cost — scene count, voice length, caption density — is
 * decided by it.
 */
/**
 * The screens a lane actually walks through, in order.
 *
 * There is no single funnel. Subtitle routes around the storyboard entirely — its words are
 * already in the footage — and Clip stops at the moments before it reaches one. This used to
 * be one hardcoded list belonging to the generate lanes, so on the two lanes that leave it
 * `indexOf` returned -1 and the whole step indicator vanished: no counter, no progress bar,
 * and the project's own title replaced by a generic label. The screen looked like it belonged
 * to a different app.
 */
const FUNNELS: Record<string, readonly Screen[]> = {
  subtitle_only: ['start', 'recipe', 'captions', 'deliver'],
  // Same shape as Subtitle, and for the same reason: both start from a finished video and
  // the screen in the middle is where the creator reads back what was heard before it is
  // committed to. Dub commits it to a voice instead of to burnt-in text.
  dub: ['start', 'recipe', 'captions', 'deliver'],
  // Same shape again: what the creator checks in the middle is the words and their timing,
  // which is exactly what the caption editor is. Narrate differs only in where those timings
  // came from — the narration made them rather than inheriting them from footage.
  narrate: ['start', 'recipe', 'captions', 'deliver'],
  // A dub whose words are written rather than heard: the middle screen is where the creator
  // reads the recap and corrects it before it is spoken.
  recap: ['start', 'recipe', 'captions', 'deliver'],
  // The moments first — which parts of the long video the clip is made of — then the same
  // editor Subtitle and Dub use, on the edit those moments became. It went to the storyboard,
  // a screen for generated pictures that a clip of the creator's own footage has none of.
  clip_long_video: ['start', 'recipe', 'clips', 'captions', 'deliver'],
}

const DEFAULT_FUNNEL = ['start', 'recipe', 'script', 'board', 'deliver'] as const

export function stepsFor(recipe: string): readonly Screen[] {
  return FUNNELS[recipe] ?? DEFAULT_FUNNEL
}

/**
 * Every screen that belongs to some lane's funnel.
 *
 * Used to tell a screen that is simply *elsewhere* — the job list, the identity kit — from
 * one that belongs to a different lane than the project is in. The first is a legitimate
 * place to be; the second is a creator stranded on a step their project does not have.
 */
const IN_A_FUNNEL: ReadonlySet<Screen> = new Set([
  ...Object.values(FUNNELS).flat(),
  ...DEFAULT_FUNNEL,
])

/**
 * Where a lane goes once its brief is answered.
 *
 * Read off the funnel, because the funnel is already the list of screens this lane has. It
 * used to be a ternary in `Shell.tsx` naming two lanes explicitly and sending everything
 * else to the script editor — so Dub, which has no script screen and no storyboard, walked
 * into both: 274 transcribed lines offered as beats to rewrite, under a button reading
 * "Make the storyboard". A lane added to `FUNNELS` now routes correctly without anyone
 * remembering this file exists.
 */
export function afterBrief(recipe: string): Screen {
  const steps = stepsFor(recipe)
  const at = steps.indexOf('recipe')
  return steps[at + 1] ?? 'board'
}

/**
 * Where a project opens when you pick it out of the list.
 *
 * The step before Deliver, which is where the work of each lane actually is: the storyboard
 * for a lane that draws pictures, the caption editor for one that subtitles. It used to be
 * `board` for everything, so opening a subtitle project showed a storyboard of forty-one
 * empty frames offering to generate them at fifteen credits each — a screen for a lane that
 * project is not in, about work it does not have.
 */
export function homeFor(recipe: string): Screen {
  const steps = stepsFor(recipe)
  const end = steps.indexOf('deliver')
  return (end > 0 ? steps[end - 1] : steps[steps.length - 1]) ?? 'recipe'
}

/**
 * Where to be, given where you are and which lane you are in.
 *
 * A subtitle project restored onto the Script screen is the bug this exists for: the screen
 * is remembered across reloads, the lane is decided by the project, and nothing checked that
 * the two agreed. It returns the same screen whenever that is reasonable — including screens
 * outside every funnel, which are always fine to be on.
 */
export function screenFor(screen: Screen, recipe: string): Screen {
  const steps = stepsFor(recipe)
  if (steps.includes(screen) || !IN_A_FUNNEL.has(screen)) return screen

  /*
   * Moved to the same *position* rather than to a fixed step.
   *
   * How far along the creator was is the thing worth keeping: someone editing captions in one
   * lane belongs at the equivalent step of the other, not sent back to the beginning. Looked
   * up in whichever funnel actually contains the screen, since it need not be the default one.
   */
  const owner =
    [...Object.values(FUNNELS), DEFAULT_FUNNEL].find((f) => f.includes(screen)) ?? DEFAULT_FUNNEL
  const was = owner.indexOf(screen)
  return steps[Math.min(was < 0 ? 1 : was, steps.length - 1)] ?? steps[0]!
}

/**
 * When each word of a caption appears, in milliseconds from the start of its scene.
 *
 * The same rule the renderer uses (`execution/compose/captions/lines.py`, `word_timings`): the
 * scene's duration split across its words weighted by length, not evenly. An even split
 * visibly lags on a long word, and a highlight drifting out of sync with the voice is the
 * first thing anyone notices.
 *
 * Kept in step with the backend deliberately. This screen exists to show what the render will
 * do — numbers of its own invention would be worse than showing none, and an earlier version
 * displayed `index * 0.42s`, which was exactly that.
 */
export function wordTimings(text: string, durationMs: number): [string, number][] {
  const words = text.split(/\s+/).filter(Boolean)
  if (!words.length) return []

  const total = words.reduce((n, w) => n + w.length, 0)
  let offset = 0
  return words.map((word) => {
    const at = offset
    offset += Math.round(durationMs * (word.length / total))
    return [word, at]
  })
}

/** What a new take of a scene holds: its finish at its tier, as the server prices it — a
 *  moving shot as a premium clip, five seconds or ten. */
export function takePrice(scene: Scene, tariff: TariffOut | undefined): number {
  if (scene.tier === 'premium_video')
    return (tariff?.scene_finish_premium ?? 60) * (scene.durationMs > 7_000 ? 2 : 1)
  return tariff?.scene_finish ?? 15
}

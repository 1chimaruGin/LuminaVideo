/**
 * An episode of a series made like a creator's sample (`lumina.execution.stages.like`): each line's shot — its clip
 * when it moves, its picture drifting slowly when it does not — the narration, music under it, and the line shown at
 * the bottom in yellow with a dark outline, the way short explainers subtitle themselves.
 *
 * A line breaks only between its phrases (the spaces the translation puts between them), never inside a word: in
 * Burmese, Thai or Chinese a break anywhere else splits a word in two. Each language is drawn in its own Noto face,
 * loaded only when it is the one shown.
 */
import { loadFont as notoJP } from '@remotion/google-fonts/NotoSansJP'
import { loadFont as notoKR } from '@remotion/google-fonts/NotoSansKR'
import { loadFont as notoMY } from '@remotion/google-fonts/NotoSansMyanmar'
import { loadFont as notoLatin } from '@remotion/google-fonts/NotoSans'
import { loadFont as notoSC } from '@remotion/google-fonts/NotoSansSC'
import { loadFont as notoTH } from '@remotion/google-fonts/NotoSansThai'
import type { CalculateMetadataFunction } from 'remotion'
import {
  AbsoluteFill,
  Audio,
  cancelRender,
  continueRender,
  delayRender,
  Img,
  interpolate,
  OffthreadVideo,
  Sequence,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'
import { Hud, Stat, Title, Verdict, type Card, type Stat as StatCard } from './extras'

export type RecipeShot = {
  start: number
  end: number
  pic: string | null
  clip: string | null
  /** The director's camera move for a still: push_in, pull_out, pan_left, pan_right, tilt_up, tilt_down, still. */
  move?: string
  /** A format's extras for this shot (`extras.tsx`), when it has them. */
  clock?: string | null
  health?: number | null
  card?: Card | null
  stat?: StatCard | null
  verdict?: string | null
}
export type RecipeProps = {
  dir: string
  length: number
  shots: RecipeShot[]
  subs: { text: string; start: number; end: number }[]
  voice: string
  music: string | null
  language: string
  /** The subtitles' language, when it is not the spoken one (English under Burmese). */
  subs_language?: string
  /** Which extras the format shows (none for most), the clock's end, and their words in this language. */
  extras?: string[]
  limit?: string
  labels?: { clock: string; last: string }
  /** An ad (Create → Ads): its words as the creator typed them, drawn over the pictures. */
  ad?: AdWords
  /** An ad's fonts: each role's family stack, most specific first (`compose.fonts.stack`). */
  fonts?: { title?: string[]; caption?: string[] }
  /** The bundled faces those stacks need, copied beside the pictures (`series._render`). */
  font_files?: { family: string; file: string; weight: string }[]
}
export type AdWords = {
  product: string
  price: string
  was: string
  offer: string
  order: string
  /** The shots the price tag shows over: the offer's. */
  tag_shots: number[]
}

const FPS = 30
const TAIL_S = 0.6

export const recipeMetadata: CalculateMetadataFunction<RecipeProps> = ({ props }) => ({
  durationInFrames: Math.max(1, Math.ceil((props.length + TAIL_S) * FPS)),
})

/** The face a language is shown in, loaded the first time it is asked for. */
const faces: Record<string, string> = {}
function face(language: string): string {
  const lang = language.split('-')[0] ?? 'en'
  if (!faces[lang]) {
    const load =
      lang === 'my'
        ? () => notoMY('normal', { weights: ['700'], subsets: ['myanmar', 'latin'] })
        : lang === 'ja'
          ? () => notoJP('normal', { weights: ['700'] })
          : lang === 'zh'
            ? () => notoSC('normal', { weights: ['700'] })
            : lang === 'ko'
              ? () => notoKR('normal', { weights: ['700'] })
              : lang === 'th'
                ? () => notoTH('normal', { weights: ['700'], subsets: ['thai', 'latin'] })
                : () => notoLatin('normal', { weights: ['700'], subsets: ['latin', 'latin-ext'] })
    faces[lang] = load().fontFamily
  }
  return faces[lang]!
}

/** Where a still's camera starts and ends: its scale, and how far across or up it has moved, in percent. A pan or
 *  a tilt is made on a picture scaled up enough that its edge never shows. */
const MOVES: Record<string, { scale: [number, number]; x: [number, number]; y: [number, number] }> = {
  still: { scale: [1.0, 1.02], x: [0, 0], y: [0, 0] },
  push_in: { scale: [1.0, 1.1], x: [0, 0], y: [0, 0] },
  pull_out: { scale: [1.1, 1.0], x: [0, 0], y: [0, 0] },
  pan_left: { scale: [1.12, 1.12], x: [4, -4], y: [0, 0] },
  pan_right: { scale: [1.12, 1.12], x: [-4, 4], y: [0, 0] },
  tilt_up: { scale: [1.12, 1.12], x: [0, 0], y: [-4, 4] },
  tilt_down: { scale: [1.12, 1.12], x: [0, 0], y: [4, -4] },
}

function Still({ src, frames, move }: { src: string; frames: number; move?: string }) {
  const frame = useCurrentFrame()
  const m = MOVES[move ?? 'push_in'] ?? MOVES.push_in!
  const span = [0, Math.max(1, frames)]
  const scale = interpolate(frame, span, m.scale)
  const x = interpolate(frame, span, m.x)
  const y = interpolate(frame, span, m.y)
  return (
    <AbsoluteFill style={{ overflow: 'hidden' }}>
      <Img
        src={src}
        style={{
          width: '100%',
          height: '100%',
          objectFit: 'cover',
          transform: `translate(${x}%, ${y}%) scale(${scale})`,
        }}
      />
    </AbsoluteFill>
  )
}

function Shot({ dir, shot, frames }: { dir: string; shot: RecipeShot; frames: number }) {
  return (
    <AbsoluteFill style={{ backgroundColor: '#000' }}>
      {/* The picture under its clip: if a longer line outlasts the clip, the picture holds instead of black. */}
      {shot.pic ? <Still src={staticFile(`${dir}/${shot.pic}`)} frames={frames} move={shot.clip ? 'still' : shot.move} /> : null}
      {shot.clip ? (
        <OffthreadVideo
          src={staticFile(`${dir}/${shot.clip}`)}
          muted
          style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover' }}
        />
      ) : null}
    </AbsoluteFill>
  )
}

/** A format's extras over one shot, timed from the shot's start. */
function Extras({ shot, prev, props, family }: { shot: RecipeShot; prev: RecipeShot | null; props: RecipeProps; family: string }) {
  const frame = useCurrentFrame()
  const since = frame / FPS
  const on = new Set(props.extras ?? [])
  const labels = props.labels ?? { clock: 'SURVIVAL CLOCK', last: "YOU'D LAST" }
  return (
    <AbsoluteFill>
      {on.has('clock') && shot.clock ? (
        <Hud
          clock={shot.clock}
          limit={props.limit ?? ''}
          health={on.has('health') ? (shot.health ?? prev?.health ?? 1) : null}
          label={labels.clock}
          family={family}
          frame={frame}
          since={prev && prev.clock === shot.clock ? 9 : since}
        />
      ) : null}
      {on.has('card') && shot.card ? <Title card={shot.card} family={family} since={since} /> : null}
      {on.has('stat') && shot.stat ? <Stat stat={shot.stat} family={family} since={since - 0.3} /> : null}
      {on.has('verdict') && shot.verdict ? <Verdict text={shot.verdict} last={labels.last} family={family} since={since - 0.5} /> : null}
      {/* The stamp as the verdict lands; a tick as the clock moves on. */}
      {on.has('verdict') && shot.verdict ? (
        <Sequence from={Math.round(0.5 * FPS)}>
          <Audio src={staticFile('sfx/stamp.mp3')} volume={0.7} />
        </Sequence>
      ) : on.has('clock') && shot.clock && shot.clock !== prev?.clock ? (
        <Audio src={staticFile('sfx/tick.mp3')} volume={0.6} />
      ) : null}
    </AbsoluteFill>
  )
}

/** An ad's faces, loaded once each from the files beside the pictures; the frame waits for them. */
const started = new Set<string>()
function loadFaces(dir: string, files: RecipeProps['font_files']) {
  for (const f of files ?? []) {
    const key = `${f.family}|${f.file}`
    if (started.has(key)) continue
    started.add(key)
    const handle = delayRender(`font ${f.family}`)
    new FontFace(f.family, `url(${staticFile(`${dir}/${f.file}`)})`, { weight: f.weight })
      .load()
      .then((face) => {
        document.fonts.add(face)
        continueRender(handle)
      })
      .catch((err) => cancelRender(err))
  }
}

/** A CSS font-family list from a stack of family names. */
function familyOf(stack: string[] | undefined, fallback: string): string {
  if (!stack?.length) return fallback
  return stack.map((f) => (f === 'serif' || f === 'sans-serif' ? f : `"${f}"`)).join(', ')
}

/** The price tag over an offer's shot: the old price struck through, the price, the offer. */
function PriceTag({ ad, title, words }: { ad: AdWords; title: string; words: string }) {
  const frame = useCurrentFrame()
  const { fps } = useVideoConfig()
  const pop = spring({ frame: frame - 4, fps, config: { damping: 14, stiffness: 140 } })
  if (!ad.price && !ad.offer) return null
  return (
    <AbsoluteFill style={{ alignItems: 'flex-end', justifyContent: 'flex-start', paddingTop: 560, paddingRight: 64 }}>
      <div
        style={{
          transform: `rotate(-3deg) scale(${0.6 + 0.4 * pop})`,
          opacity: pop,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-end',
          gap: 6,
          padding: '28px 36px 30px',
          borderRadius: 34,
          background: '#fffaf2',
          color: '#24160d',
          boxShadow: '0 30px 70px -20px rgba(0,0,0,.6)',
          maxWidth: 640,
        }}
      >
        {ad.was ? (
          <span style={{ fontFamily: words, fontSize: 34, color: 'rgba(36,22,13,.5)', textDecoration: 'line-through', fontSynthesis: 'none' }}>
            {ad.was}
          </span>
        ) : null}
        {ad.price ? (
          <span style={{ fontFamily: title, fontWeight: 600, fontSize: 104, lineHeight: 1.05, letterSpacing: '-0.02em', fontSynthesis: 'none' }}>
            {ad.price}
          </span>
        ) : null}
        {ad.offer ? (
          <span
            style={{
              marginTop: 8,
              padding: '6px 18px',
              borderRadius: 999,
              background: '#e8c47e',
              color: '#2a1a06',
              fontFamily: words,
              fontWeight: 600,
              fontSize: 34,
              lineHeight: 1.6,
              fontSynthesis: 'none',
            }}
          >
            {ad.offer}
          </span>
        ) : null}
      </div>
    </AbsoluteFill>
  )
}

/** The end card over the last shot: the product, and how to order, in the creator's words. */
function EndCard({ ad, title, words }: { ad: AdWords; title: string; words: string }) {
  const frame = useCurrentFrame()
  const { fps } = useVideoConfig()
  const up = spring({ frame, fps, config: { damping: 18, stiffness: 120 } })
  return (
    <AbsoluteFill style={{ justifyContent: 'flex-end' }}>
      <div
        style={{
          transform: `translateY(${(1 - up) * 100}%)`,
          margin: '0 48px 150px',
          padding: '48px 52px 56px',
          borderRadius: 44,
          background: 'rgba(14,12,11,.82)',
          backdropFilter: 'blur(18px)',
          color: '#fff',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 18,
          textAlign: 'center',
        }}
      >
        <div style={{ fontFamily: title, fontWeight: 600, fontSize: 84, lineHeight: 1.15, fontSynthesis: 'none' }}>{ad.product}</div>
        <div style={{ width: 90, height: 3, borderRadius: 3, background: '#e8c47e' }} />
        {ad.price || ad.offer ? (
          <div style={{ fontFamily: words, fontSize: 40, lineHeight: 1.7, color: '#e8c47e', fontSynthesis: 'none' }}>
            {[ad.price, ad.offer].filter(Boolean).join(' · ')}
          </div>
        ) : null}
        {ad.order ? (
          <div style={{ fontFamily: words, fontWeight: 600, fontSize: 48, lineHeight: 1.7, fontSynthesis: 'none' }}>{ad.order}</div>
        ) : null}
      </div>
    </AbsoluteFill>
  )
}

/** An ad's caption: the picked face, white over a soft shade, never bolder than the face is. */
function AdLine({ text, family }: { text: string; family: string }) {
  const frame = useCurrentFrame()
  const opacity = interpolate(frame, [0, 4], [0, 1], { extrapolateRight: 'clamp' })
  return (
    <AbsoluteFill style={{ justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 250 }}>
      <div
        style={{
          width: 940,
          textAlign: 'center',
          fontFamily: family,
          fontWeight: 600,
          fontSynthesis: 'none',
          fontSize: text.length > 70 ? 50 : 58,
          lineHeight: 1.6,
          color: '#fff',
          textShadow: '0 2px 18px rgba(0,0,0,.65), 0 1px 3px rgba(0,0,0,.5)',
          opacity,
        }}
      >
        {text
          .split(' ')
          .filter(Boolean)
          .map((phrase, k) => (
            <span key={k}>
              {k ? ' ' : ''}
              <span style={{ whiteSpace: 'nowrap' }}>{phrase}</span>
            </span>
          ))}
      </div>
    </AbsoluteFill>
  )
}

function Line({ text, family }: { text: string; family: string }) {
  const frame = useCurrentFrame()
  const opacity = interpolate(frame, [0, 4], [0, 1], { extrapolateRight: 'clamp' })
  return (
    <AbsoluteFill style={{ justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 230 }}>
      <div
        style={{
          width: 960,
          textAlign: 'center',
          fontFamily: family,
          fontWeight: 700,
          //: A long line (a creator's own sentence) a little smaller, so it stays in three rows.
          fontSize: text.length > 90 ? 46 : 56,
          lineHeight: 1.55,
          color: '#ffe100',
          WebkitTextStroke: '10px #000',
          paintOrder: 'stroke fill',
          textShadow: '0 4px 12px rgba(0,0,0,.55)',
          opacity,
        }}
      >
        {text
          .split(' ')
          .filter(Boolean)
          .map((phrase, k) => (
            <span key={k}>
              {k ? ' ' : ''}
              <span style={{ whiteSpace: 'nowrap' }}>{phrase}</span>
            </span>
          ))}
      </div>
    </AbsoluteFill>
  )
}

export function Recipe(props: RecipeProps) {
  const { fps, durationInFrames } = useVideoConfig()
  const family = face(props.language)
  const subsFamily = face(props.subs_language ?? props.language)
  const at = (s: number) => Math.round(s * fps)
  const ad = props.ad
  if (ad) loadFaces(props.dir, props.font_files)
  //: An ad's two faces, each falling back to the language's own for letters it lacks.
  const title = familyOf(props.fonts?.title, subsFamily)
  const words = familyOf(props.fonts?.caption, subsFamily)
  const last = props.shots.length - 1
  return (
    <AbsoluteFill style={{ backgroundColor: '#000' }}>
      {props.shots.map((shot, k) => {
        const from = at(shot.start)
        const to = k === last ? durationInFrames : at(shot.end)
        return (
          <Sequence key={k} from={from} durationInFrames={Math.max(1, to - from)}>
            <Shot dir={props.dir} shot={shot} frames={to - from} />
            {props.extras?.length ? (
              <Extras shot={shot} prev={k ? props.shots[k - 1]! : null} props={props} family={family} />
            ) : null}
            {ad ? (
              <AbsoluteFill style={{ background: 'linear-gradient(180deg, rgba(0,0,0,0) 62%, rgba(0,0,0,.5) 100%)' }} />
            ) : null}
            {ad && k !== last && ad.tag_shots.includes(k) ? <PriceTag ad={ad} title={title} words={words} /> : null}
            {ad && k === last ? <EndCard ad={ad} title={title} words={words} /> : null}
          </Sequence>
        )
      })}
      {props.subs.map((s, k) =>
        //: An ad's last line is the end card's: said, and shown there rather than twice.
        ad && k === last ? null : (
          <Sequence key={`s${k}`} from={at(s.start)} durationInFrames={Math.max(1, at(s.end + 0.15) - at(s.start))}>
            {ad ? <AdLine text={s.text} family={words} /> : <Line text={s.text} family={subsFamily} />}
          </Sequence>
        ),
      )}
      <Audio src={staticFile(`${props.dir}/${props.voice}`)} />
      {props.music ? (
        <Audio
          src={staticFile(`${props.dir}/${props.music}`)}
          loop
          volume={(f) => interpolate(f, [0, durationInFrames - fps, durationInFrames], [0.12, 0.12, 0], { extrapolateRight: 'clamp' })}
        />
      ) : null}
    </AbsoluteFill>
  )
}

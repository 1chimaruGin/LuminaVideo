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
  Img,
  interpolate,
  OffthreadVideo,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion'

export type RecipeShot = { start: number; end: number; pic: string | null; clip: string | null }
export type RecipeProps = {
  dir: string
  length: number
  shots: RecipeShot[]
  subs: { text: string; start: number; end: number }[]
  voice: string
  music: string | null
  language: string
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

function Still({ src, frames }: { src: string; frames: number }) {
  const frame = useCurrentFrame()
  const scale = interpolate(frame, [0, Math.max(1, frames)], [1.0, 1.08])
  return (
    <AbsoluteFill style={{ overflow: 'hidden' }}>
      <Img src={src} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${scale})` }} />
    </AbsoluteFill>
  )
}

function Shot({ dir, shot, frames }: { dir: string; shot: RecipeShot; frames: number }) {
  return (
    <AbsoluteFill style={{ backgroundColor: '#000' }}>
      {/* The picture under its clip: if a longer line outlasts the clip, the picture holds instead of black. */}
      {shot.pic ? <Still src={staticFile(`${dir}/${shot.pic}`)} frames={frames} /> : null}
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
          fontSize: 56,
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
  const at = (s: number) => Math.round(s * fps)
  return (
    <AbsoluteFill style={{ backgroundColor: '#000' }}>
      {props.shots.map((shot, k) => {
        const from = at(shot.start)
        const to = k === props.shots.length - 1 ? durationInFrames : at(shot.end)
        return (
          <Sequence key={k} from={from} durationInFrames={Math.max(1, to - from)}>
            <Shot dir={props.dir} shot={shot} frames={to - from} />
          </Sequence>
        )
      })}
      {props.subs.map((s, k) => (
        <Sequence key={`s${k}`} from={at(s.start)} durationInFrames={Math.max(1, at(s.end + 0.15) - at(s.start))}>
          <Line text={s.text} family={family} />
        </Sequence>
      ))}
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

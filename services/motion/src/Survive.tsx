/**
 * "Could You Survive?": Stick, a stickman drawn here in code (so he is the same in every shot and every episode),
 * dropped into a sketched place, with the Survival Clock ticking to each beat, a health bar draining, and the
 * verdict stamped at the end. Captions are lit word by word with the second language under them, and Lumina's
 * mark sits inside what TikTok leaves visible.
 *
 * Everything an episode is comes in as props, written by the server (`lumina.series`): the shots, the timed
 * beats, the subtitles and the clock's words. Its pictures, voice and music are files in `public/<dir>/`; the
 * sounds every episode shares are in `public/sfx/`.
 */
import type { CSSProperties } from 'react'
import { AbsoluteFill, Audio, Img, Sequence, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig, type CalculateMetadataFunction } from 'remotion'
import { loadFont as anton } from '@remotion/google-fonts/Anton'
import { loadFont as montserrat } from '@remotion/google-fonts/Montserrat'
import { loadFont as myanmar } from '@remotion/google-fonts/NotoSansMyanmar'
import { loadFont as mono } from '@remotion/google-fonts/JetBrainsMono'
import { Captions, type Beat } from './captions'

const HEAD = anton().fontFamily
const CAP = montserrat('normal', { weights: ['800'], subsets: ['latin'] }).fontFamily
const MY = myanmar('normal', { weights: ['700'], subsets: ['myanmar', 'latin'] }).fontFamily
const CLOCK = mono('normal', { weights: ['700'], subsets: ['latin'] }).fontFamily

const FPS = 30
/** Burmese has no letters in Anton or JetBrains Mono: such text is set in Noto Sans Myanmar, a size smaller. */
const burmese = (t: string) => /[\u1000-\u109f]/.test(t)
const INK = '#1c1b19'
const PAPER = '#f3eee3'
const ICE = '#2f7fd6'
const RED = '#d23a32'
const SAFE_RIGHT = 140
const DARK_WASH =
  'linear-gradient(to bottom, rgba(10,11,16,0.82) 0%, rgba(10,11,16,0.62) 26%, rgba(10,11,16,0) 40%, rgba(10,11,16,0) 58%, rgba(10,11,16,0.7) 64%, rgba(10,11,16,0.82) 84%, rgba(10,11,16,0.3) 94%)'
const WASH =
  'linear-gradient(to bottom, rgba(243,238,227,0.9) 0%, rgba(243,238,227,0.8) 26%, rgba(243,238,227,0) 40%, rgba(243,238,227,0) 58%, rgba(243,238,227,0.82) 64%, rgba(243,238,227,0.88) 84%, rgba(243,238,227,0.3) 94%)'
const GROUND = 1150

type Card = { kicker: string; big: string; small?: string }
/** A picture of a thing: standing on the ground beside Stick, shown large beside him, or thrown from his hand. */
type Prop = { name: string; place: 'stand' | 'show' | 'throw' }
type Shot = {
  bg: string
  /** Whether "you" is in this shot; a close-up of a thing has nobody in it. */
  you?: boolean
  /** The picture is dark (space, night): the words over it are light. */
  dark?: boolean
  clock: string
  health: number
  stick: Pose
  card?: Card
  stat?: { big: string; small: string }
  props?: Prop[]
  breath?: boolean
  wind?: boolean
  blood?: boolean
  dizzy?: boolean
  drops?: boolean
  heat?: boolean
  verdict?: string
  /** An extra layer on (a hoodie, a coat): grey over his body and arms. */
  layer?: boolean
  hands?: 'cold' | 'hot'
  legs?: 'wet'
}
/** The words on the clock and the verdict, in the episode's language. */
type Clock = { label: string; limit: string; last: string }
export type SurviveProps = {
  dir: string
  shots: Shot[]
  beats: Beat[]
  subs: Record<string, string>
  length: number
  clock: Clock
  /** Wind under everything: an episode set somewhere cold or stormy. */
  wind?: boolean
  /** Stick is "you", drawn here on top of the pictures; anyone else is in the pictures. */
  stick?: boolean
}

const LEAD = 0.4
const TAIL = 2.2
/** How long an episode runs: its voice, a breath before it and the verdict's hold after. */
export const surviveMetadata: CalculateMetadataFunction<SurviveProps> = async ({ props }) => ({
  durationInFrames: Math.ceil((LEAD + props.length + TAIL) * FPS),
})

// ------------------------------------------------------------------ Stick

type Pose = 'stand' | 'hug' | 'hunch' | 'brace' | 'diagram' | 'shiver' | 'toss' | 'sit' | 'shrug'
/** Angles in degrees from straight down (positive swings toward screen right): upper and lower arm, upper and
 *  lower leg, each side; the torso's lean; the head's tilt; how far the hips drop (sitting). */
type Rig = { la: [number, number]; ra: [number, number]; ll: [number, number]; rl: [number, number]; lean: number; tilt: number; drop: number }

const RIGS: Record<Pose, Rig> = {
  stand: { la: [-18, -8], ra: [18, 8], ll: [-8, -3], rl: [8, 3], lean: 0, tilt: 0, drop: 0 },
  hug: { la: [-28, 95], ra: [28, -95], ll: [-7, -3], rl: [7, 3], lean: 0, tilt: -6, drop: 0 },
  hunch: { la: [-22, 100], ra: [22, -100], ll: [-6, 4], rl: [6, -4], lean: 10, tilt: 16, drop: 10 },
  brace: { la: [-120, -160], ra: [140, 175], ll: [-16, -6], rl: [14, 18], lean: -14, tilt: -10, drop: 6 },
  diagram: { la: [-62, -70], ra: [62, 70], ll: [-12, -6], rl: [12, 6], lean: 0, tilt: 0, drop: 0 },
  shiver: { la: [-26, 100], ra: [26, -100], ll: [-6, 2], rl: [6, -2], lean: 6, tilt: 10, drop: 6 },
  toss: { la: [-30, -15], ra: [160, 140], ll: [-10, -4], rl: [12, 6], lean: -6, tilt: -12, drop: 0 },
  sit: { la: [-30, 130], ra: [30, -130], ll: [-150, -12], rl: [150, 12], lean: 4, tilt: 20, drop: 160 },
  shrug: { la: [-50, -140], ra: [50, 140], ll: [-8, -3], rl: [8, 3], lean: 0, tilt: 12, drop: 0 },
}

const mix = (a: Rig, b: Rig, k: number): Rig => {
  const m = (x: number, y: number) => x + (y - x) * k
  const p = (x: [number, number], y: [number, number]): [number, number] => [m(x[0], y[0]), m(x[1], y[1])]
  return { la: p(a.la, b.la), ra: p(a.ra, b.ra), ll: p(a.ll, b.ll), rl: p(a.rl, b.rl), lean: m(a.lean, b.lean), tilt: m(a.tilt, b.tilt), drop: m(a.drop, b.drop) }
}

const at = (x: number, y: number, deg: number, len: number): [number, number] => {
  const r = (deg * Math.PI) / 180
  return [x + Math.sin(r) * len, y + Math.cos(r) * len]
}

function Stick({ rig, x, scale, frame, hoodie, legs, hands, shake }: { rig: Rig; x: number; scale: number; frame: number; hoodie: boolean; legs: string; hands?: string; shake: number }) {
  const hip: [number, number] = [0, -170 + rig.drop]
  const neck = at(hip[0], hip[1], 180 + rig.lean, 150)
  const head = at(neck[0], neck[1], 180 + rig.lean + rig.tilt * 0.4, 46)
  const limb = (from: [number, number], [a, b]: [number, number], l1: number, l2: number) => {
    const mid = at(from[0], from[1], a, l1)
    return [mid, at(mid[0], mid[1], b, l2)] as const
  }
  const [lE, lH] = limb(neck, rig.la, 72, 68)
  const [rE, rH] = limb(neck, rig.ra, 72, 68)
  const [lK, lF] = limb(hip, rig.ll, 86, 84)
  const [rK, rF] = limb(hip, rig.rl, 86, 84)
  const jx = shake ? Math.sin(frame * 2.7) * shake : 0
  const path = (pts: readonly (readonly [number, number])[]) => 'M' + pts.map((p) => p.join(' ')).join(' L')
  return (
    <svg width={1080} height={1920} style={{ position: 'absolute', left: 0, top: 0, overflow: 'visible' }}>
      <defs>
        <filter id="boil">
          <feTurbulence type="fractalNoise" baseFrequency="0.035" numOctaves={2} seed={Math.floor(frame / 4)} />
          <feDisplacementMap in="SourceGraphic" scale={4} />
        </filter>
      </defs>
      <g transform={`translate(${x + jx} ${GROUND}) scale(${scale})`} filter="url(#boil)" strokeLinecap="round" strokeLinejoin="round" fill="none">
        <ellipse cx={0} cy={4} rx={70} ry={10} fill="rgba(40,40,40,0.12)" stroke="none" />
        <path d={path([lF, lK, hip, rK, rF])} stroke={legs} strokeWidth={15} />
        {hoodie ? <path d={path([hip, neck])} stroke="#8e9095" strokeWidth={34} /> : null}
        <path d={path([hip, neck])} stroke={INK} strokeWidth={9} />
        <path d={path([lH, lE, neck, rE, rH])} stroke={hoodie ? '#8e9095' : INK} strokeWidth={hoodie ? 15 : 9} />
        {hands ? (
          <>
            <circle cx={lH[0]} cy={lH[1]} r={11} fill={hands} stroke="none" />
            <circle cx={rH[0]} cy={rH[1]} r={11} fill={hands} stroke="none" />
          </>
        ) : null}
        {hoodie ? <circle cx={head[0]} cy={head[1] + 4} r={44} stroke="#8e9095" strokeWidth={14} /> : null}
        <circle cx={head[0]} cy={head[1]} r={34} fill={PAPER} stroke={INK} strokeWidth={9} />
        <circle cx={head[0] - 11} cy={head[1] - 4} r={3.6} fill={INK} stroke="none" />
        <circle cx={head[0] + 11} cy={head[1] - 4} r={3.6} fill={INK} stroke="none" />
        <path d={`M${head[0] - 9} ${head[1] + 14} L${head[0] + 9} ${head[1] + 14}`} stroke={INK} strokeWidth={4} />
      </g>
    </svg>
  )
}

/** Where Stick's mouth and hands are on screen, for the breath and the blood arrows. */
function anchors(rig: Rig, x: number, scale: number) {
  const hip: [number, number] = [0, -170 + rig.drop]
  const neck = at(hip[0], hip[1], 180 + rig.lean, 150)
  const head = at(neck[0], neck[1], 180 + rig.lean + rig.tilt * 0.4, 46)
  const s = (p: [number, number]): [number, number] => [x + p[0] * scale, GROUND + p[1] * scale]
  const mid = (from: [number, number], [a, b]: [number, number]) => {
    const e = at(from[0], from[1], a, 72)
    return at(e[0], e[1], b, 68)
  }
  return { mouth: s([head[0] + 20, head[1] + 12]), chest: s(at(hip[0], hip[1], 180 + rig.lean, 115)), lHand: s(mid(neck, rig.la)), rHand: s(mid(neck, rig.ra)), head: s(head) }
}

// ------------------------------------------------------------------- pieces

function Background({ name, dir }: { name: string; dir: string }) {
  if (name === 'paper') return <AbsoluteFill style={{ background: PAPER }} />
  return <Img src={staticFile(`${dir}/${name}.png`)} style={{ position: 'absolute', width: '100%', height: '100%', objectFit: 'cover' }} />
}

const healthColour = (h: number) => (h > 0.6 ? '#3aa76d' : h > 0.3 ? '#e09b2d' : RED)

function Hud({ clock, limit, health, frame, since, label, light }: { clock: string; limit: string; health: number; frame: number; since: number; label: string; light?: boolean }) {
  const flick = health < 0.15 ? 0.55 + 0.45 * Math.abs(Math.sin(frame / 5)) : 1
  const pop = interpolate(since, [0, 0.12, 0.3], [1.12, 1.12, 1], { extrapolateRight: 'clamp' })
  return (
    <div style={{ position: 'absolute', top: 170, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 14 }}>
      <div style={{ fontFamily: burmese(label) ? MY : CAP, fontWeight: 800, fontSize: burmese(label) ? 28 : 24, letterSpacing: burmese(label) ? 0 : 6, color: light ? 'rgba(255,255,255,0.75)' : '#6d6a63' }}>{label}</div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 14, transform: `scale(${pop})` }}>
        <span style={{ fontFamily: CLOCK, fontWeight: 700, fontSize: 104, color: light ? '#fff' : INK, letterSpacing: 2, lineHeight: 1 }}>{clock}</span>
        <span style={{ fontFamily: CLOCK, fontWeight: 700, fontSize: 34, color: light ? 'rgba(255,255,255,0.6)' : '#8a867d' }}>/ {limit}</span>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, opacity: flick }}>
        <svg width={34} height={30} viewBox="0 0 24 22"><path d="M12 21s-9-5.6-9-12a5 5 0 0 1 9-3 5 5 0 0 1 9 3c0 6.4-9 12-9 12z" fill={healthColour(health)} /></svg>
        <div style={{ width: 520, height: 22, borderRadius: 12, border: `4px solid ${light ? '#fff' : INK}`, background: light ? 'rgba(0,0,0,0.4)' : PAPER, overflow: 'hidden' }}>
          <div style={{ width: `${health * 100}%`, height: '100%', background: healthColour(health) }} />
        </div>
      </div>
    </div>
  )
}

function Title({ card, since, light }: { card: Card; since: number; light?: boolean }) {
  const k = spring({ frame: since * FPS, fps: FPS, config: { damping: 14 } })
  return (
    <div style={{ position: 'absolute', top: 390, left: 70, right: 70, textAlign: 'center', opacity: k, transform: `translateY(${(1 - k) * 30}px)` }}>
      <div style={{ fontFamily: burmese(card.kicker) ? MY : CAP, fontWeight: 800, fontSize: 32, letterSpacing: burmese(card.kicker) ? 0 : 7, color: ICE, textTransform: 'uppercase' }}>{card.kicker}</div>
      <div style={{ fontFamily: burmese(card.big) ? MY : HEAD, fontWeight: 700, fontSize: burmese(card.big) ? 66 : card.big.length > 24 ? 84 : 100, lineHeight: burmese(card.big) ? 1.5 : 1.02, color: light ? '#fff' : INK, marginTop: 14, textTransform: 'uppercase' }}>{card.big}</div>
      {card.small ? <div style={{ fontFamily: burmese(card.small) ? MY : HEAD, fontWeight: 700, fontSize: burmese(card.small) ? 46 : 60, lineHeight: burmese(card.small) ? 1.6 : 1.1, color: RED, marginTop: 8 }}>{card.small}</div> : null}
    </div>
  )
}

function Stat({ big, small, since, light }: { big: string; small: string; since: number; light?: boolean }) {
  const k = spring({ frame: since * FPS, fps: FPS, config: { damping: 12 } })
  return (
    <div style={{ position: 'absolute', top: 470, left: 60, right: 60, textAlign: 'center', transform: `scale(${0.8 + 0.2 * k})`, opacity: k }}>
      <div style={{ fontFamily: burmese(big) ? MY : HEAD, fontWeight: 700, fontSize: burmese(big) ? 76 : big.length > 10 ? 104 : 150, color: ICE, lineHeight: burmese(big) ? 1.5 : 1 }}>{big}</div>
      <div style={{ fontFamily: burmese(small) ? MY : CAP, fontWeight: 800, fontSize: burmese(small) ? 34 : 38, lineHeight: burmese(small) ? 1.7 : 1.2, color: light ? '#fff' : INK, marginTop: 16 }}>{small}</div>
    </div>
  )
}

function Verdict({ text, since, last, light }: { text: string; since: number; last: string; light?: boolean }) {
  const slam = spring({ frame: since * FPS, fps: FPS, config: { damping: 9, stiffness: 160 } })
  return (
    <div style={{ position: 'absolute', top: 440, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 18 }}>
      <div style={{ fontFamily: burmese(last) ? MY : CAP, fontWeight: 800, fontSize: 36, letterSpacing: burmese(last) ? 0 : 8, color: light ? '#fff' : INK }}>{last}</div>
      <div style={{ transform: `rotate(-7deg) scale(${interpolate(slam, [0, 1], [2.4, 1])})`, opacity: interpolate(slam, [0, 0.25], [0, 0.92], { extrapolateRight: 'clamp' }), border: `9px solid ${RED}`, borderRadius: 14, padding: '6px 34px', fontFamily: burmese(text) ? MY : HEAD, fontWeight: 700, fontSize: burmese(text) ? 62 : 104, lineHeight: burmese(text) ? 1.6 : 1.1, color: RED, textTransform: 'uppercase', letterSpacing: 2 }}>{text}</div>
    </div>
  )
}

/** A prop is drawn on paper of its own: multiplied, so its ink sits in the scene, and its paper faded out toward
 *  its edges, so no square of a slightly different paper shows around it. */
const FADE = 'radial-gradient(closest-side, #000 62%, transparent 100%)'
function Picture({ name, dir, style }: { name: string; dir: string; style: CSSProperties }) {
  return <Img src={staticFile(`${dir}/${name}.png`)} style={{ position: 'absolute', mixBlendMode: 'multiply', maskImage: FADE, WebkitMaskImage: FADE, ...style }} />
}

// --------------------------------------------------------------------- film

export function Survive({ dir, shots, beats, subs, length, clock, wind, stick = true }: SurviveProps) {
  const frame = useCurrentFrame()
  const { fps } = useVideoConfig()
  const t = frame / fps
  const v = t - LEAD
  const starts = beats.map((b, i) => (i === 0 ? 0 : b.start - 0.15))
  let i = 0
  while (i < starts.length - 1 && v >= starts[i + 1]!) i++
  const shot = shots[i] ?? shots[0]!
  const prev = shots[i - 1] ?? shot
  const since = v - (starts[i] ?? 0)
  const beat = beats[i]!
  const k = interpolate(since, [0, 0.45], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const ease = 1 - (1 - k) ** 3
  const rig = mix(RIGS[prev.stick], RIGS[shot.stick], i === 0 ? 1 : ease)
  const diagram = shot.stick === 'diagram'
  const sx = diagram ? 540 : 430
  const scale = diagram ? 1.55 : 1
  const health = prev.health + (shot.health - prev.health) * ease
  const bgFade = shot.bg === prev.bg ? 1 : interpolate(since, [0, 0.35], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const push = 1 + interpolate(since, [0, 8], [0, 0.05], { extrapolateRight: 'clamp' })
  const a = anchors(rig, sx, scale)
  const legs = shot.legs === 'wet' ? '#24406e' : '#3e67ad'
  //: Stick, and what is drawn on him, only when he is "you" and in this shot.
  const drawn = stick && shot.you !== false
  const shown = shot.props?.find((p) => p.place === 'show')

  return (
    <AbsoluteFill style={{ background: PAPER }}>
      <AbsoluteFill style={{ transform: `scale(${push})` }}>
        <Background name={prev.bg} dir={dir} />
        <AbsoluteFill style={{ opacity: bgFade }}>
          <Background name={shot.bg} dir={dir} />
        </AbsoluteFill>
      </AbsoluteFill>

      {/* Where the words go — the clock and title at the top, the captions low — a soft paper wash
          over a picture, so its lines never fight them; the middle, where Stick stands, stays clear. */}
      <AbsoluteFill style={{ background: shot.dark ? DARK_WASH : WASH, opacity: (prev.bg === 'paper' ? 0 : 1) * (1 - bgFade) + (shot.bg === 'paper' ? 0 : 1) * bgFade }} />

      {shot.props
        ?.filter((p) => p.place === 'stand')
        .map((p) => <Picture key={p.name} name={p.name} dir={dir} style={{ left: 600, top: GROUND - 560, height: 600 }} />)}

      {drawn && shot.wind
        ? Array.from({ length: 14 }, (_, n) => {
            const y = 760 + ((n * 97) % 420)
            const x = 1200 - (((t * (520 + (n % 4) * 90) + n * 211) % 1500))
            return <div key={n} style={{ position: 'absolute', left: x, top: y, width: 140 + (n % 3) * 60, height: 4, borderRadius: 3, background: 'rgba(120,150,190,0.45)' }} />
          })
        : null}

      {drawn && shot.blood
        ? [a.lHand, a.rHand].map(([hx, hy], n) => {
            const [cx, cy] = a.chest
            const p = (since * 0.8 + n * 0.3) % 1
            return (
              <svg key={n} width={1080} height={1920} style={{ position: 'absolute', left: 0, top: 0 }}>
                <path d={`M${hx} ${hy} Q ${(hx + cx) / 2} ${Math.min(hy, cy) - 120} ${cx} ${cy}`} stroke={RED} strokeWidth={7} fill="none" strokeDasharray="18 16" strokeDashoffset={-since * 120} opacity={0.85} />
                <circle cx={hx + (cx - hx) * p} cy={hy + (cy - hy) * p - Math.sin(p * Math.PI) * 120} r={9} fill={RED} />
              </svg>
            )
          })
        : null}

      {shown ? <Picture name={shown.name} dir={dir} style={{ left: 40, top: 520, width: 560, transform: `rotate(-6deg) translateY(${(1 - ease) * 60}px)`, opacity: ease }} /> : null}
      {drawn && shot.drops
        ? Array.from({ length: 6 }, (_, n) => {
            const p = (since * 0.9 + n / 6) % 1
            return <div key={n} style={{ position: 'absolute', left: 170 + n * 62, top: 950 + p * 160, width: 14, height: 20, borderRadius: '50% 50% 50% 50% / 60% 60% 40% 40%', background: ICE, opacity: 1 - p }} />
          })
        : null}

      {drawn ? <Stick rig={rig} x={shown ? 760 : sx} scale={scale} frame={frame} hoodie={Boolean(shot.layer)} legs={legs} hands={shot.hands === 'cold' ? ICE : shot.hands === 'hot' ? RED : undefined} shake={shot.stick === 'shiver' ? 5 : shot.stick === 'hunch' ? 1.5 : 0} /> : null}

      {drawn && shot.breath
        ? Array.from({ length: 3 }, (_, n) => {
            const p = ((since + n * 0.45) % 1.35) / 1.35
            return <div key={n} style={{ position: 'absolute', left: a.mouth[0] + p * 90, top: a.mouth[1] - p * 40, width: 30 + p * 70, height: 22 + p * 50, borderRadius: '50%', background: 'rgba(255,255,255,0.9)', border: '3px solid rgba(110,130,160,0.5)', opacity: 1 - p, transform: 'translate(-50%,-50%)' }} />
          })
        : null}

      {drawn && shot.dizzy
        ? [-1, 1].map((n) => (
            <div key={n} style={{ position: 'absolute', left: a.head[0] + n * 62 - 16, top: a.head[1] - 120 + Math.sin(since * 4 + n) * 10, fontFamily: HEAD, fontSize: 64, color: ICE, transform: `rotate(${n * 14 + Math.sin(since * 3) * 8}deg)`, opacity: interpolate(since, [0.6, 1], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }) }}>?</div>
          ))
        : null}

      {drawn && shot.heat ? (
        <svg width={1080} height={1920} style={{ position: 'absolute', left: 0, top: 0 }}>
          {[-1, 0, 1].map((n) => (
            <path key={n} d={`M${a.head[0] + n * 50} ${a.head[1] - 60} q 12 -22 0 -44 q -12 -22 0 -44`} stroke={RED} strokeWidth={6} fill="none" opacity={0.5 + 0.5 * Math.sin(since * 6 + n)} transform={`translate(0 ${-((since * 30) % 20)})`} />
          ))}
        </svg>
      ) : null}
      {shot.props
        ?.filter((p) => p.place === 'throw')
        .map((p) => (
        <Picture key={p.name} name={p.name} dir={dir} style={{ left: a.rHand[0] - 160 + since * 150, top: a.rHand[1] - 200 - since * 120 + since * since * 70, width: 300, transform: `rotate(${since * 160}deg)`, opacity: interpolate(since, [2.4, 3.2], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }) }} />
        ))}

      <Hud clock={shot.clock} limit={clock.limit} health={health} frame={frame} since={shot.clock === prev.clock ? 9 : since} label={clock.label} light={shot.dark} />
      {shot.card ? <Title card={shot.card} since={since} light={shot.dark} /> : null}
      {shot.stat ? <Stat big={shot.stat.big} small={shot.stat.small} since={since - 0.3} light={shot.dark} /> : null}
      {shot.verdict ? <Verdict text={shot.verdict} since={since - 0.5} last={clock.last} light={shot.dark} /> : null}

      {beat ? <Captions beat={beat} t={v} sub={subs[String(i)]} dark={shot.dark} /> : null}

      {/* Lumina's mark bottom right, inside what TikTok leaves visible. */}
      <div style={{ position: 'absolute', right: SAFE_RIGHT + 6, top: 1150, padding: '8px 16px', borderRadius: 999, background: 'rgba(28,27,25,0.72)' }}>
        <Img src={staticFile('brand/lumina-mark.png')} style={{ display: 'block', width: 170 }} />
      </div>

      {/* A faint paper grain over everything, so code-drawn parts sit on the same paper as the sketches. */}
      <svg width={1080} height={1920} style={{ position: 'absolute', left: 0, top: 0, mixBlendMode: 'multiply', opacity: 0.18, pointerEvents: 'none' }}>
        <filter id="grain">
          <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves={2} seed={3} />
          <feColorMatrix values="0 0 0 0 0.45  0 0 0 0 0.42  0 0 0 0 0.38  0 0 0 0.6 0" />
        </filter>
        <rect width={1080} height={1920} filter="url(#grain)" />
      </svg>

      <Sequence from={Math.round(LEAD * fps)}>
        <Audio src={staticFile(`${dir}/voice.wav`)} />
      </Sequence>
      {/* The score, looped quietly under the whole episode and faded at both ends. */}
      <Audio src={staticFile(`${dir}/music.mp3`)} loop volume={(f) => 0.08 * Math.min(1, f / (1.5 * fps), Math.max(0, (LEAD + length + TAIL - f / fps) / 1.5))} />
      {wind ? <Audio src={staticFile('sfx/wind.mp3')} loop volume={(f) => 0.1 * Math.min(1, f / fps, Math.max(0, (length - f / fps) / 1.5))} /> : null}
      {shots.map((s, n) => {
        const from = Math.round((LEAD + (starts[n] ?? 0)) * fps)
        const changed = n === 0 || s.clock !== shots[n - 1]!.clock
        return (
          <Sequence key={n} from={from + (s.verdict ? Math.round(0.5 * fps) : 0)} durationInFrames={Math.round(1.2 * fps)}>
            {s.verdict ? <Audio src={staticFile('sfx/stamp.mp3')} volume={0.7} /> : changed ? <Audio src={staticFile('sfx/tick.mp3')} volume={0.6} /> : null}
          </Sequence>
        )
      })}
    </AbsoluteFill>
  )
}

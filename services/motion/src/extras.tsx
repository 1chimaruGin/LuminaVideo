/**
 * A format's on-screen extras, over the pictures of an episode made in a recipe (`Recipe.tsx`): the survival clock
 * with its health bar, a title card, a big number and the verdict stamp. They were Could You Survive?'s own, drawn
 * over sketchbook paper (`Survive.tsx`); here they sit over full-colour pictures, so they are light on a soft dark
 * panel, and a card fades after a moment so the picture behind it is seen.
 *
 * Every word comes in the episode's language from the server (`like.props`): the cards as the writer wrote them and
 * Gemini put them, the clock's label and the line over the verdict.
 */
import { loadFont as mono } from '@remotion/google-fonts/JetBrainsMono'
import { interpolate, spring } from 'remotion'

const CLOCK = mono('normal', { weights: ['700'], subsets: ['latin'] }).fontFamily
const FPS = 30
const RED = '#e5483f'
const ICE = '#7cc0ff'
const PANEL = 'rgba(12, 12, 14, 0.58)'
/** Where the cards end: below the faces (the pictures keep their subject in the upper two thirds), and always above
 *  the subtitles, however tall the card — a card of three lines hung from a fixed top ran into them (8 Nov 2026). The
 *  subtitles take up to three rows from 230 px above the bottom. */
const CARD_BOTTOM = 540
/** How long a card or a number stays before it fades, so the picture is seen. */
const CARD_S = 2.6

export type Card = { kicker: string; big: string; small?: string }
export type Stat = { big: string; small: string }

const healthColour = (h: number) => (h > 0.6 ? '#3aa76d' : h > 0.3 ? '#e09b2d' : RED)

/** The clock, its end, and — when the format has one — the health bar under it, at the top of every shot.
 *  Could You Survive?'s survival clock has both; One Day As…'s day clock has no bar. */
export function Hud({
  clock,
  limit,
  health,
  label,
  family,
  frame,
  since,
}: {
  clock: string
  limit: string
  /** Null: no health bar. */
  health: number | null
  label: string
  family: string
  frame: number
  since: number
}) {
  const flick = health !== null && health < 0.15 ? 0.55 + 0.45 * Math.abs(Math.sin(frame / 5)) : 1
  const pop = interpolate(since, [0, 0.12, 0.3], [1.12, 1.12, 1], { extrapolateRight: 'clamp' })
  return (
    <div
      style={{
        position: 'absolute',
        top: 110,
        left: '50%',
        transform: 'translateX(-50%)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 10,
        padding: '16px 36px 20px',
        borderRadius: 28,
        background: PANEL,
      }}
    >
      <div style={{ fontFamily: family, fontWeight: 700, fontSize: 24, letterSpacing: 5, color: 'rgba(255,255,255,0.75)' }}>
        {label}
      </div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, transform: `scale(${pop})` }}>
        <span style={{ fontFamily: CLOCK, fontWeight: 700, fontSize: 88, color: '#fff', lineHeight: 1 }}>{clock}</span>
        {limit ? (
          <span style={{ fontFamily: CLOCK, fontWeight: 700, fontSize: 30, color: 'rgba(255,255,255,0.6)' }}>/ {limit}</span>
        ) : null}
      </div>
      {health === null ? null : (
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, opacity: flick }}>
        <svg width={30} height={27} viewBox="0 0 24 22">
          <path d="M12 21s-9-5.6-9-12a5 5 0 0 1 9-3 5 5 0 0 1 9 3c0 6.4-9 12-9 12z" fill={healthColour(health)} />
        </svg>
        <div style={{ width: 440, height: 20, borderRadius: 12, border: '4px solid #fff', background: 'rgba(0,0,0,0.4)', overflow: 'hidden' }}>
          <div style={{ width: `${Math.max(0, Math.min(1, health)) * 100}%`, height: '100%', background: healthColour(health) }} />
        </div>
      </div>
      )}
    </div>
  )
}

/** How a card comes in, and fades after CARD_S so the picture is seen. */
function shown(since: number, damping: number): { k: number; fade: number } {
  const k = spring({ frame: Math.max(0, since) * FPS, fps: FPS, config: { damping } })
  const fade = interpolate(since, [CARD_S, CARD_S + 0.5], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  return { k, fade }
}

const box = {
  position: 'absolute' as const,
  left: 70,
  right: 70,
  textAlign: 'center' as const,
  padding: '26px 30px',
  borderRadius: 32,
  background: PANEL,
}

/** The title on the first shot (and the last): the kicker, the situation, the place. */
export function Title({ card, family, since }: { card: Card; family: string; since: number }) {
  const { k, fade } = shown(since, 14)
  return (
    <div style={{ ...box, bottom: CARD_BOTTOM, opacity: k * fade, transform: `translateY(${(1 - k) * 30}px)` }}>
      <div style={{ fontFamily: family, fontWeight: 700, fontSize: 32, letterSpacing: 6, color: ICE, textTransform: 'uppercase' }}>{card.kicker}</div>
      <div style={{ fontFamily: family, fontWeight: 700, fontSize: card.big.length > 24 ? 70 : 86, lineHeight: 1.15, color: '#fff', marginTop: 12, textTransform: 'uppercase' }}>
        {card.big}
      </div>
      {card.small ? <div style={{ fontFamily: family, fontWeight: 700, fontSize: 48, lineHeight: 1.25, color: RED, marginTop: 8 }}>{card.small}</div> : null}
    </div>
  )
}

/** One big number for the conditions or a threat, and what it is. */
export function Stat({ stat, family, since }: { stat: Stat; family: string; since: number }) {
  const { k, fade } = shown(since, 12)
  return (
    <div style={{ ...box, bottom: CARD_BOTTOM, opacity: k * fade, transform: `scale(${0.8 + 0.2 * k})` }}>
      <div style={{ fontFamily: family, fontWeight: 700, fontSize: stat.big.length > 10 ? 100 : 140, color: ICE, lineHeight: 1.05 }}>{stat.big}</div>
      <div style={{ fontFamily: family, fontWeight: 700, fontSize: 38, lineHeight: 1.3, color: '#fff', marginTop: 12 }}>{stat.small}</div>
    </div>
  )
}

/** The verdict, stamped, under the line that leads to it; it stays to the end of its shot. */
export function Verdict({ text, last, family, since }: { text: string; last: string; family: string; since: number }) {
  const slam = spring({ frame: Math.max(0, since) * FPS, fps: FPS, config: { damping: 9, stiffness: 160 } })
  return (
    <div style={{ ...box, bottom: CARD_BOTTOM, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 18 }}>
      <div style={{ fontFamily: family, fontWeight: 700, fontSize: 34, letterSpacing: 6, color: '#fff' }}>{last}</div>
      <div
        style={{
          transform: `rotate(-7deg) scale(${interpolate(slam, [0, 1], [2.4, 1])})`,
          opacity: interpolate(slam, [0, 0.25], [0, 0.95], { extrapolateRight: 'clamp' }),
          border: `9px solid ${RED}`,
          borderRadius: 14,
          padding: '6px 30px',
          fontFamily: family,
          fontWeight: 700,
          fontSize: text.length > 14 ? 64 : 88,
          lineHeight: 1.2,
          color: RED,
          textTransform: 'uppercase',
          background: 'rgba(0,0,0,0.35)',
        }}
      >
        {text}
      </div>
    </div>
  )
}

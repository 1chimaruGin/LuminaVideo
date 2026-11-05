import type React from 'react'
/**
 * Captions shared by the explainer shows: the narration in short phrases with the spoken word lit, and a second
 * language under it. When the narration is in a language read sentence by sentence (Burmese), the sentence being
 * said is shown whole, with the English under it.
 */
import { loadFont as montserrat } from '@remotion/google-fonts/Montserrat'
import { loadFont as myanmar } from '@remotion/google-fonts/NotoSansMyanmar'

const CAP = montserrat('normal', { weights: ['800'], subsets: ['latin'] }).fontFamily
const MY = myanmar('normal', { weights: ['700'], subsets: ['myanmar', 'latin'] }).fontFamily
const INK = '#1c1b19'
const ICE = '#2f7fd6'
const SAFE_RIGHT = 140

export type Word = { w: string; start: number; end: number }
export type Beat = { text: string; start: number; end: number; words: Word[]; parts?: { text: string; start: number; end: number }[] }

/** Which beat is being spoken at t (seconds from the start of the voice). */
export function beatAt(beats: Beat[], t: number): number {
  let i = 0
  while (i < beats.length - 1 && t >= beats[i + 1]!.start - 0.15) i++
  return i
}

/** Words of the beat in short phrases, the phrase being spoken shown, its spoken word lit. */
export function Captions({ beat, t, sub, paper = '#f3eee3', panel = false, dark = false }: { beat: Beat; t: number; sub?: string; paper?: string; panel?: boolean; dark?: boolean }) {
  //: Over a painting, light words with a dark shadow; over paper, ink words with a paper glow.
  const ink = dark ? '#ffffff' : INK
  const lit = dark ? '#f2c46d' : ICE
  const soft = dark ? 'rgba(255,255,255,0.86)' : '#55524c'
  const glow = dark ? '0 2px 10px rgba(0,0,0,0.9), 0 0 3px rgba(0,0,0,0.9)' : `0 0 10px ${paper}, 0 0 4px ${paper}`
  const box = { position: 'absolute', left: 60, right: SAFE_RIGHT, top: panel ? undefined : 1240, bottom: 400, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: panel ? 'flex-end' : undefined, textAlign: 'center', gap: 16 } as const
  //: Over a collage, the words sit at the top on a paper panel of their own: the lower band is where the
  //: collage's own notes and numbers land, and the top of the desk is always empty.
  const wrap = (children: React.ReactNode) => (panel ? <div style={{ ...box, top: 190, bottom: undefined, justifyContent: 'flex-start' }}><div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12, padding: '16px 24px', borderRadius: 18, background: 'rgba(243,236,222,0.94)', boxShadow: '0 6px 18px rgba(40,30,20,0.25)' }}>{children}</div></div> : <div style={box}>{children}</div>)
  //: Burmese spoken: the sentence being said, whole (it is not timed word by word), and the English under it.
  if (beat.parts?.length) {
    const part = [...beat.parts].reverse().find((p) => t >= p.start - 0.1) ?? beat.parts[0]!
    return wrap(
      <>
        <div style={{ fontFamily: MY, fontWeight: 700, fontSize: 46, lineHeight: 1.65, color: ink, textShadow: glow }}>{part.text}</div>
        {sub ? <div style={{ fontFamily: CAP, fontWeight: 800, fontSize: 30, lineHeight: 1.3, color: soft, textShadow: glow }}>{sub}</div> : null}
      </>,
    )
  }
  const chunks: Word[][] = [[]]
  for (const w of beat.words) {
    const cur = chunks[chunks.length - 1]!
    cur.push(w)
    if (cur.length >= 6 || /[.,?!…:]$/.test(w.w)) chunks.push([])
  }
  const live = chunks.filter((c) => c.length)
  const chunk = [...live].reverse().find((c) => t >= c[0]!.start - 0.05) ?? live[0]!
  return wrap(
    <>
      <div style={{ fontFamily: CAP, fontWeight: 800, fontSize: 56, lineHeight: 1.15, color: ink, textShadow: glow }}>
        {chunk.map((w, i) => (
          <span key={i} style={{ color: t >= w.start && t < w.end + 0.15 ? lit : ink }}>
            {w.w}{' '}
          </span>
        ))}
      </div>
      {sub ? <div style={{ fontFamily: MY, fontWeight: 700, fontSize: 36, lineHeight: 1.7, color: dark ? soft : '#3c3a36', textShadow: glow }}>{sub}</div> : null}
    </>,
  )
}


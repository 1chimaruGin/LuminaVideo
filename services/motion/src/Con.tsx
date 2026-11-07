/**
 * Ported from research/motion/src/Con.tsx (the first seventeen episodes); the Studio renders it for a Long Con
 * episode (`lumina.execution.stages.longcon`).
 *
 * "The Long Con": a crime-boss chimpanzee shows his two rookies who set up something everyone believes
 * (con_write.py). His office at night (the hook, the rookies' interjections, the outro), and his evidence board for
 * the story: one sepia evidence photo per phrase, pinned as it is said, the camera travelling from one to the next
 * along a red string, typed labels and rubber stamps on the key beats. English captions with the word being said
 * lit, a subtitle in a second language under them as Lumina draws one, and Lumina's mark in the corner.
 */
import { loadFont as anton } from '@remotion/google-fonts/Anton'
import { loadFont as montserrat } from '@remotion/google-fonts/Montserrat'
import { loadFont as myanmar } from '@remotion/google-fonts/NotoSansMyanmar'
import { loadFont as courier } from '@remotion/google-fonts/CourierPrime'
import { loadFont as sketch } from '@remotion/google-fonts/CabinSketch'
import { loadFont as marker } from '@remotion/google-fonts/PermanentMarker'
import { loadFont as caveat } from '@remotion/google-fonts/Caveat'
import { AbsoluteFill, Audio, Easing, Img, Sequence, interpolate, random, spring, staticFile, useCurrentFrame, useVideoConfig, type CalculateMetadataFunction } from 'remotion'

const HEAD = anton().fontFamily
const CAP = montserrat('normal', { weights: ['800'], subsets: ['latin'] }).fontFamily
const MY = myanmar('normal', { weights: ['700'], subsets: ['myanmar', 'latin'] }).fontFamily
const TYPE = courier('normal', { weights: ['700'], subsets: ['latin'] }).fontFamily
const CHALKED = sketch('normal', { weights: ['700'], subsets: ['latin'] }).fontFamily
const LIPSTICK = marker('normal', { weights: ['400'], subsets: ['latin'] }).fontFamily
const HAND = caveat('normal', { weights: ['700'], subsets: ['latin'] }).fontFamily
const FPS = 30
const W = 1080
const H = 810
const TOP = 400
// TikTok draws over the video: its tabs along the top, its buttons down the right from mid-screen, the name and
// description along the bottom. Everything that must be read stays inside these.
const SAFE_RIGHT = 140
const SAFE_BOTTOM = 1520
const GAP = 0.45
const ASKED = 0.6 // after a question, a beat for it to land
const CUT = 0.3
const TAIL = 1.8
const CLIP = 30
const FADE = 1.5
// An evidence card on the board: the photo, its white border, the strip its label is typed on.
const CARD = 780
const BORDER = 18
const PHOTO_H = Math.round(((CARD - 2 * BORDER) * 2) / 3)
const STRIP = 64
const CARD_H = BORDER + PHOTO_H + STRIP
const STEP = 880
const MOVE = 0.55

type Who = 'boss' | 'koala' | 'capybara' | 'panda' | 'madame' | 'auntie'
// A line may be heard over a picture instead of the room ("still", one of the episode's baked pictures): the thing
// being talked about, shown before anyone talks about it.
type Line = { who: Who; say: string; pose: string; shot?: 'all' | 'three' | 'close'; still?: string }
type Item = Line | { say: string; pic: string; label?: string; stamp?: string; money?: boolean }
/** The episode's room, how its story is shown, and who is in it (show.json). */
type Show = { room: 'office' | 'diner' | 'gym' | 'mill' | 'parlour' | 'kitchen' | 'exchange' | 'store'; device: 'board' | 'table' | 'chalk' | 'slides' | 'mirror' | 'cards' | 'tv' | 'tags'; cast: Who[]; number?: number; panda?: string }
const EP1: Show = { room: 'office', device: 'board', cast: ['boss', 'koala', 'capybara'], number: 1 }
type Episode = { title: string; hook: Line[]; story: Item[]; outro: Line[] }
type Word = { w: string; start: number; end: number }
type Said = { words: Word[]; end: number }
type Sub = { text: string; from: number; to: number }
type Group = { words: Word[]; from: number; to: number }

type Shot =
  | { kind: 'office'; from: number; to: number; line: Line; poses: Record<Who, string>; words: Word[] }
  | { kind: 'board'; from: number; to: number; k: number; pic: string; label?: string; stamp?: string; money?: boolean }

export type ConProps = {
  episode: string
  subs?: string
  number?: number
  shots?: Shot[]
  groups?: Group[]
  subtitles?: Sub[]
  clips?: { src: string; from: number; to: number }[]
  cuts?: number[]
  stamps?: number[]
  coins?: number[]
  office?: [number, number][]
  show?: Show
  music?: number
  length?: number
  dir?: string
  title?: string
}

/** Words in groups of up to four, broken after punctuation or a pause, each shown until the next. */
function grouped(words: Word[]): Group[] {
  const out: Word[][] = []
  let cur: Word[] = []
  for (const w of words) {
    if (cur.length && w.start - cur[cur.length - 1]!.end > 0.6) {
      out.push(cur)
      cur = []
    }
    cur.push(w)
    if (cur.length >= 4 || (cur.length >= 2 && /[.,!?;:]$/.test(w.w))) {
      out.push(cur)
      cur = []
    }
  }
  if (cur.length) out.push(cur)
  return out.map((g) => ({ words: g, from: g[0]!.start - 0.05, to: g[g.length - 1]!.end + 0.35 }))
}

/** A long subtitle in turns, a sentence or two at a time (each for its share of the time), so it never grows past two
 *  lines under the captions and into the corner mark. */
function split(text: string, from: number, to: number): Sub[] {
  const parts: string[] = []
  // Sentences, and a sentence still too long for two lines at its commas (၊).
  const pieces = text
    .split(/(?<=[။?!])\s*/)
    .filter(Boolean)
    .flatMap((x) => (x.length > 60 ? x.split(/(?<=[၊])\s*/).filter(Boolean) : [x]))
    .flatMap((x) => {
      // Still too long: broken between phrases (Burmese puts a space only between phrases).
      if (x.length <= 50) return [x]
      const out: string[] = []
      for (const w of x.split(' ')) {
        if (out.length && out[out.length - 1]!.length + w.length < 46) out[out.length - 1] += ` ${w}`
        else out.push(w)
      }
      return out
    })
  for (const s of pieces) {
    const last = parts[parts.length - 1]
    if (last !== undefined && last.length + s.length < 40) parts[parts.length - 1] = `${last} ${s}`
    else parts.push(s)
  }
  const total = parts.reduce((n, s) => n + s.length, 0)
  let at = from
  return parts.map((s) => {
    const end = at + ((to - from) * s.length) / total
    const sub = { text: s, from: at, to: end }
    at = end
    return sub
  })
}

export const conMetadata: CalculateMetadataFunction<ConProps> = async ({ props }) => {
  //: The Studio's render hands the episode's files over as `ep/` (`render.mjs`); the research episodes kept them
  //: under `cons/<slug>`.
  const dir = props.dir || `cons/${props.episode}`
  const get = async <T,>(name: string): Promise<T | null> => {
    const r = await fetch(staticFile(`${dir}/${name}`))
    return r.ok ? ((await r.json()) as T) : null
  }
  const [v, timing, subsIn, showIn] = await Promise.all([get<Episode>('video.json'), get<Record<string, Said>>('timing.json'), props.subs ? get<Record<string, string>>(`subs.${props.subs}.json`) : null, get<Show>('show.json')])
  const show = showIn ?? EP1
  if (!v || !timing) throw new Error(`${dir}: video.json and timing.json are needed`)
  let music = 0
  while (music < 8 && (await fetch(staticFile(`${dir}/music${music + 1}.mp3`), { method: 'HEAD' })).ok) music++
  const shots: Shot[] = []
  const groups: Group[] = []
  const subtitles: Sub[] = []
  const clips: { src: string; from: number; to: number }[] = []
  const cuts: number[] = []
  const stamps: number[] = []
  const poses: Record<Who, string> = { boss: 'cuff', koala: 'notes', capybara: 'notes', panda: show.panda === 'shaker' ? 'flex' : 'munch', madame: 'compact', auntie: 'spatula' }
  const coins: number[] = []
  const shift = (ws: Word[], by: number) => ws.map((w) => ({ ...w, start: w.start + by, end: w.end + by }))
  let t = 0.3
  let place: 'office' | 'board' = 'office'
  const go = (to: 'office' | 'board') => {
    if (place !== to) {
      cuts.push(t)
      t += CUT
      place = to
    }
  }
  const line = (l: Line, name: string, shot: 'all' | 'close') => {
    go('office')
    const said = timing[name]!
    const start = t
    const ws = shift(said.words, start)
    shots.push({ kind: 'office', from: start - 0.1, to: 0, line: { ...l, shot }, poses: { ...poses }, words: ws })
    poses[l.who] = l.pose
    clips.push({ src: `${dir}/voice/${name}.mp3`, from: start, to: start + said.end + 0.6 })
    groups.push(...grouped(ws))
    if (subsIn?.[name]) subtitles.push(...split(subsIn[name], start - 0.05, start + said.end + 0.3))
    t = start + said.end + (l.say.trim().endsWith('?') ? ASKED : GAP)
  }
  v.hook.forEach((l, k) => line(l, `hook${k}`, l.shot === 'close' ? 'close' : 'all'))
  // The story: the narration between interjections was read in one go ("n0", "n1", ...).
  let k = 0
  let n = 0
  let run: { item: Extract<Item, { pic: string }>; k: number }[] = []
  const narrate = () => {
    if (!run.length) return
    go('board')
    const said = timing[`n${n}`]!
    const start = t
    const ws = shift(said.words, start)
    clips.push({ src: `${dir}/voice/n${n}.mp3`, from: start, to: start + said.end + 0.6 })
    let i = 0
    run.forEach(({ item, k: index }, j) => {
      const count = item.say.split(/\s+/).length
      const mine = ws.slice(i, i + count)
      const from = j === 0 ? start - 0.1 : mine[0]!.start - 0.08
      shots.push({ kind: 'board', from, to: 0, k: index, pic: item.pic, label: item.label, stamp: item.stamp, money: item.money })
      if (item.stamp) stamps.push(from + 0.45)
      if (item.money) coins.push(from + 0.3)
      const next = ws[i + count]
      // A long phrase is shown a few words at a time, so the captions stay short above TikTok's text.
      const parts = grouped(mine)
      parts[parts.length - 1]!.to = next ? next.start - 0.05 : mine[mine.length - 1]!.end + 0.4
      groups.push(...parts)
      i += count
    })
    // Subtitles a sentence at a time, the ids con_translate.py gave them ("s3-5": shots 3 to 5).
    if (subsIn) {
      const first = run[0]!.k
      const last = run[run.length - 1]!.k
      let wi = 0
      const at = run.map(({ item }) => {
        const s = ws[wi]
        wi += item.say.split(/\s+/).length
        return { s, e: ws[wi - 1] }
      })
      for (const [id, text] of Object.entries(subsIn)) {
        const m = /^s(\d+)-(\d+)$/.exec(id)
        if (!m) continue
        const a = Number(m[1])
        const b = Number(m[2])
        if (a < first || b > last) continue
        subtitles.push(...split(text, at[a - first]!.s!.start - 0.05, at[b - first]!.e!.end + 0.3))
      }
    }
    t = start + said.end + 0.5
    run = []
    n++
  }
  v.story.forEach((item, index) => {
    if ('pic' in item) {
      run.push({ item, k: k++ })
      return
    }
    narrate()
    line(item, `i${index}`, 'close')
  })
  narrate()
  v.outro.forEach((l, j) => line(l, `outro${j}`, l.shot === 'close' ? 'close' : 'all'))
  const length = t + TAIL
  shots.forEach((s, j) => {
    s.to = j + 1 < shots.length ? shots[j + 1]!.from : length
  })
  // Subtitles never overlap: each gives way to the next.
  subtitles.sort((a, b) => a.from - b.from).forEach((s, j) => {
    if (subtitles[j + 1]) s.to = Math.min(s.to, subtitles[j + 1]!.from)
  })
  groups.sort((a, b) => a.from - b.from).forEach((g, j) => {
    if (groups[j + 1]) g.to = Math.min(g.to, groups[j + 1]!.from)
  })
  const office: [number, number][] = []
  shots.forEach((s) => {
    if (s.kind !== 'office') return
    const last = office[office.length - 1]
    if (last && Math.abs(last[1] - s.from) < 0.5) last[1] = s.to
    else office.push([s.from, s.to])
  })
  return {
    durationInFrames: Math.ceil(length * FPS),
    props: { ...props, shots, groups, subtitles, clips, cuts, stamps, coins, office, music, length, dir, title: v.title, show, number: show.number },
  }
}

function useT() {
  return useCurrentFrame() / FPS
}

// The Panda may be in another outfit this episode (show.json "panda"), with his own set of poses.
let outfit: string | undefined
const pose = (who: Who, p: string) => staticFile(`cons/cast/${who === 'panda' && outfit ? `panda-${outfit}` : who}_${p}.webp`)

/** A character standing on (x, bottom), h tall, breathing, and bobbing on each word it says. */
function Character({ who, p, x, bottom, h, words, flip }: { who: Who; p: string; x: number; bottom: number; h: number; words?: Word[]; flip?: boolean }) {
  const t = useT()
  const said = words?.filter((w) => w.start <= t).pop()
  const bob = said ? 0.03 * Math.exp(-(t - said.start) * 11) : 0
  const breathe = 0.007 * Math.sin(t * 2.4 + { boss: 0, koala: 1.7, capybara: 3.1, panda: 4.4, madame: 5.3, auntie: 2.4 }[who])
  const s = bob + breathe
  return (
    <div style={{ position: 'absolute', left: x, top: bottom, transform: 'translate(-50%, -100%)' }}>
      <Img src={pose(who, p)} style={{ height: h, display: 'block', transformOrigin: '50% 100%', transform: `scale(${(flip ? -1 : 1) * (1 + s)}, ${1 - s})`, filter: 'drop-shadow(0 18px 18px rgba(0,0,0,0.55))' }} />
    </div>
  )
}

// Where each of them stands in each room, kept left of TikTok's buttons, which cover the right of the frame from
// about its middle down.
type Spot = { x: number; h: number; origin: string; close: number }
const SPOTS: Record<Show['room'], Partial<Record<Who, Spot>>> = {
  office: {
    koala: { x: 150, h: 500, origin: '14% 62%', close: 400 },
    capybara: { x: 370, h: 500, origin: '34% 62%', close: 450 },
    panda: { x: 380, h: 550, origin: '35% 60%', close: 470 },
    boss: { x: 700, h: 680, origin: '65% 58%', close: 470 },
  },
  diner: {
    koala: { x: 125, h: 490, origin: '12% 62%', close: 400 },
    capybara: { x: 310, h: 490, origin: '29% 62%', close: 450 },
    panda: { x: 510, h: 550, origin: '47% 60%', close: 470 },
    boss: { x: 745, h: 680, origin: '69% 58%', close: 470 },
  },
  mill: {
    koala: { x: 125, h: 490, origin: '12% 62%', close: 400 },
    capybara: { x: 310, h: 490, origin: '29% 62%', close: 450 },
    panda: { x: 510, h: 550, origin: '47% 60%', close: 470 },
    boss: { x: 745, h: 680, origin: '69% 58%', close: 470 },
  },
  gym: {
    koala: { x: 125, h: 490, origin: '12% 62%', close: 400 },
    capybara: { x: 310, h: 490, origin: '29% 62%', close: 450 },
    panda: { x: 510, h: 550, origin: '47% 60%', close: 470 },
    boss: { x: 745, h: 680, origin: '69% 58%', close: 470 },
  },
  store: {
    auntie: { x: 210, h: 600, origin: '19% 58%', close: 430 },
    koala: { x: 470, h: 500, origin: '44% 60%', close: 430 },
    madame: { x: 470, h: 650, origin: '44% 56%', close: 470 },
    boss: { x: 765, h: 680, origin: '70% 58%', close: 470 },
  },
  exchange: {
    koala: { x: 150, h: 500, origin: '14% 62%', close: 400 },
    capybara: { x: 370, h: 500, origin: '34% 62%', close: 450 },
    boss: { x: 720, h: 680, origin: '66% 58%', close: 470 },
  },
  kitchen: {
    auntie: { x: 230, h: 600, origin: '21% 58%', close: 430 },
    panda: { x: 480, h: 560, origin: '44% 60%', close: 470 },
    koala: { x: 480, h: 500, origin: '44% 60%', close: 430 },
    boss: { x: 760, h: 680, origin: '70% 58%', close: 470 },
  },
  parlour: {
    koala: { x: 190, h: 480, origin: '18% 62%', close: 400 },
    capybara: { x: 295, h: 480, origin: '27% 62%', close: 450 },
    madame: { x: 470, h: 650, origin: '44% 56%', close: 470 },
    boss: { x: 765, h: 680, origin: '70% 58%', close: 470 },
  },
}
const AMBIENCE: Record<Show['room'], string> = { office: 'cons/rain.mp3', diner: 'cons/diner.mp3', gym: 'cons/gym.mp3', mill: 'cons/mill.mp3', parlour: 'cons/parlour.mp3', kitchen: 'cons/kitchen.mp3', exchange: 'cons/exchange.mp3', store: 'cons/store.mp3' }

/** The room the gang talks in: all of them, or the one speaking close. */
function Office({ s, show, dir }: { s: Extract<Shot, { kind: 'office' }>; show: Show; dir: string }) {
  const t = useT()
  if (s.line.still) {
    return (
      <AbsoluteFill style={{ overflow: 'hidden', background: '#000' }}>
        <Img src={staticFile(`${dir}/baked/${s.line.still}.jpg`)} style={{ width: W, height: H, objectFit: 'cover', transform: `scale(${interpolate(t, [s.from, s.to], [1.0, 1.07])})` }} />
        <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.55 }} />
      </AbsoluteFill>
    )
  }
  const close = s.line.shot === 'close'
  const push = interpolate(t, [s.from, s.to], [1, 1.035])
  const p = (who: Who) => (s.line.who === who ? s.line.pose : s.poses[who])
  const spots = SPOTS[show.room]
  const spot = spots[s.line.who]!
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#000' }}>
      <div style={{ position: 'absolute', inset: 0, transformOrigin: close ? spot.origin : '50% 60%', transform: `scale(${(close ? 1.4 : 1) * push})` }}>
        <Img src={staticFile(`cons/${show.room}.jpg`)} style={{ width: W, height: H, display: 'block', filter: close ? 'blur(2px) brightness(0.85)' : undefined }} />
      </div>
      {close ? (
        <Character who={s.line.who} p={p(s.line.who)} x={spot.close} bottom={H + 420} h={1180} words={s.words} flip={s.line.who === 'boss'} />
      ) : (
        (['auntie', 'koala', 'capybara', 'panda', 'madame', 'boss'] as Who[])
          .filter((who) => show.cast.includes(who))
          .map((who) => <Character key={who} who={who} p={p(who)} x={spots[who]!.x} bottom={H - 8} h={spots[who]!.h} words={s.line.who === who ? s.words : undefined} flip={who === 'boss'} />)
      )}
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.55 }} />
    </AbsoluteFill>
  )
}

/** Where card k is pinned on the board: along a wandering line, each a little crooked. */
function spot(k: number) {
  const ys = [-110, 80, -30, 130, -90, 40]
  return { x: k * STEP, y: ys[k % ys.length]! + (random(`y${k}`) - 0.5) * 50, r: (random(`r${k}`) - 0.5) * 7 }
}

const pin = (k: number) => {
  const c = spot(k)
  return { x: c.x, y: c.y - CARD_H / 2 + 20 }
}

/** One evidence card: the photo, its label typed in, and a stamp slammed on. */
function Card({ k, pic, label, stamp, from, dir, now }: { k: number; pic: string; label?: string; stamp?: string; from: number; dir: string; now: boolean }) {
  const t = useT()
  const frame = useCurrentFrame()
  const c = spot(k)
  const drop = now ? interpolate(t, [from, from + MOVE * 0.8], [1.12, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic) }) : 1
  const typed = label ? label.slice(0, Math.floor(label.length * interpolate(t, [from + 0.3, from + 0.3 + label.length * 0.035], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }))) : ''
  const slam = stamp ? spring({ frame: frame - Math.round((from + 0.45) * FPS), fps: FPS, config: { damping: 13, stiffness: 220 } }) : 0
  const shown = stamp && t >= from + 0.45
  return (
    <div style={{ position: 'absolute', left: c.x - CARD / 2, top: c.y - CARD_H / 2, width: CARD, height: CARD_H, transform: `rotate(${c.r}deg) scale(${drop})`, background: '#efe6d2', boxShadow: `0 ${18 * drop}px ${30 * drop}px rgba(0,0,0,0.6)` }}>
      <Img src={staticFile(`${dir}/baked/${pic}.jpg`)} style={{ position: 'absolute', left: BORDER, top: BORDER, width: CARD - 2 * BORDER, height: PHOTO_H, objectFit: 'cover' }} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: BORDER + PHOTO_H, height: STRIP, display: 'flex', alignItems: 'center', justifyContent: 'center', fontFamily: TYPE, fontWeight: 700, fontSize: 34, letterSpacing: 2, color: '#2c2118' }}>{typed}</div>
      {shown ? (
        <div style={{ position: 'absolute', right: 40, bottom: STRIP + 30, transform: `rotate(-11deg) scale(${interpolate(slam, [0, 1], [2.4, 1])})`, opacity: interpolate(slam, [0, 0.3], [0, 0.9], { extrapolateRight: 'clamp' }), border: '7px solid #b3121b', borderRadius: 8, padding: '4px 22px', fontFamily: HEAD, fontSize: 68, letterSpacing: 4, color: '#b3121b', background: 'rgba(239,230,210,0.15)' }}>{stamp}</div>
      ) : null}
    </div>
  )
}

/** The evidence board, the camera on the card being talked about, travelling to each new one along the string. */
function Board({ s, shots, dir }: { s: Extract<Shot, { kind: 'board' }>; shots: Extract<Shot, { kind: 'board' }>[]; dir: string }) {
  const t = useT()
  const e = s.k === 0 ? 1 : interpolate(t, [s.from, s.from + MOVE], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.inOut(Easing.cubic) })
  const a = spot(Math.max(0, s.k - 1))
  const b = spot(s.k)
  const cx = a.x + (b.x - a.x) * e
  const cy = a.y + (b.y - a.y) * e
  const p = interpolate(t, [s.from, s.to], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const open = s.k === 0 ? interpolate(t, [s.from, s.from + 0.8], [0.82, 1], { extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic) }) : 1
  const z = (1 - 0.14 * Math.sin(Math.PI * e)) * (1 + 0.04 * p) * open
  const seen = shots.filter((x) => x.k <= s.k && x.k >= s.k - 3)
  const segment = (from: number, to: number, part: number) => {
    const p0 = pin(from)
    const p1 = pin(to)
    const len = Math.hypot(p1.x - p0.x, p1.y - p0.y) * part
    const angle = Math.atan2(p1.y - p0.y, p1.x - p0.x)
    return <div key={`l${to}`} style={{ position: 'absolute', left: p0.x, top: p0.y - 2, width: len, height: 4, background: '#a3161d', boxShadow: '0 3px 4px rgba(0,0,0,0.45)', transformOrigin: '0 50%', transform: `rotate(${angle}rad)` }} />
  }
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#2a1a10' }}>
      <div style={{ position: 'absolute', left: 0, top: 0, transformOrigin: '0 0', transform: `translate(${W / 2 - cx * z}px, ${H / 2 - cy * z}px) scale(${z})` }}>
        <div style={{ position: 'absolute', left: -2400, top: -2400, width: (shots.length + 6) * STEP, height: 4800, backgroundImage: `url(${staticFile('cons/cork.jpg')})`, backgroundSize: '760px 760px', filter: 'brightness(0.8)' }} />
        {seen.map((x) => (
          <Card key={x.k} k={x.k} pic={x.pic} label={x.label} stamp={x.stamp} from={x.from} dir={dir} now={x.k === s.k} />
        ))}
        {seen.filter((x) => x.k > 0 && x.k > s.k - 3).map((x) => segment(x.k - 1, x.k, x.k === s.k ? e : 1))}
        {seen.map((x) => {
          const q = pin(x.k)
          return <div key={`p${x.k}`} style={{ position: 'absolute', left: q.x - 13, top: q.y - 13, width: 26, height: 26, borderRadius: 13, background: 'radial-gradient(circle at 35% 35%, #ff8a8a, #c4161e 55%, #6d0a0e)', boxShadow: '0 4px 5px rgba(0,0,0,0.5)' }} />
        })}
      </div>
      {/* The desk lamp's pool of light, and the dark round it. */}
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse at 45% 40%, rgba(255,190,110,0.12), rgba(0,0,0,0) 55%)' }} />
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.8 }} />
    </AbsoluteFill>
  )
}

/** Where napkin k lands on the table: near the middle, each a little off and crooked, so they pile up. */
function lands(k: number) {
  return { x: W / 2 - 40 + (random(`tx${k}`) - 0.5) * 140, y: H / 2 + (random(`ty${k}`) - 0.5) * 60, r: (random(`tr${k}`) - 0.5) * 14 }
}

/** One napkin sketch slid onto the table from the Boss's side, with its order ticket and its stamp. */
function Napkin({ k, pic, label, stamp, money, from, dir, now }: { k: number; pic: string; label?: string; stamp?: string; money?: boolean; from: number; dir: string; now: boolean }) {
  const t = useT()
  const frame = useCurrentFrame()
  const c = lands(k)
  const e = now ? interpolate(t, [from, from + 0.45], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic) }) : 1
  const x = c.x + (1 - e) * 520
  const y = c.y + (1 - e) * 380
  const r = c.r + (1 - e) * 22
  const typed = label ? label.slice(0, Math.floor(label.length * interpolate(t, [from + 0.35, from + 0.35 + label.length * 0.035], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }))) : ''
  const slam = stamp ? spring({ frame: frame - Math.round((from + 0.45) * FPS), fps: FPS, config: { damping: 13, stiffness: 220 } }) : 0
  const slide = money ? interpolate(t, [from + 0.3, from + 0.7], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic) }) : 0
  const dim = now ? 0 : 0.35
  return (
    <>
      <div style={{ position: 'absolute', left: x, top: y, transform: `translate(-50%, -50%) rotate(${r}deg)`, filter: `drop-shadow(0 10px 14px rgba(0,0,0,0.5)) brightness(${1 - dim})` }}>
        <Img src={staticFile(`${dir}/baked/${pic}.png`)} style={{ height: 600, display: 'block' }} />
        {stamp && t >= from + 0.45 ? (
          <div style={{ position: 'absolute', right: 30, bottom: 40, transform: `rotate(-11deg) scale(${interpolate(slam, [0, 1], [2.4, 1])})`, opacity: interpolate(slam, [0, 0.3], [0, 0.9], { extrapolateRight: 'clamp' }), border: '7px solid #b3121b', borderRadius: 8, padding: '4px 20px', fontFamily: HEAD, fontSize: 60, letterSpacing: 4, color: '#b3121b' }}>{stamp}</div>
        ) : null}
      </div>
      {now && label ? (
        <div style={{ position: 'absolute', left: 40, top: H - 150, transform: `rotate(-4deg) translateY(${(1 - e) * 200}px)`, background: '#f6f2e6', padding: '14px 22px', fontFamily: TYPE, fontWeight: 700, fontSize: 32, letterSpacing: 2, color: '#2d2824', boxShadow: '0 8px 14px rgba(0,0,0,0.45)', minWidth: 120 }}>{typed}</div>
      ) : null}
      {now && money ? (
        <Img src={staticFile('cons/coins.png')} style={{ position: 'absolute', left: W - 300 + (1 - slide) * 400, top: H - 250, width: 190, filter: 'drop-shadow(0 6px 8px rgba(0,0,0,0.5))' }} />
      ) : null}
    </>
  )
}

/** The diner table seen from above: each shot a napkin sketch slid onto the pile. */
function Table({ s, shots, dir }: { s: Extract<Shot, { kind: 'board' }>; shots: Extract<Shot, { kind: 'board' }>[]; dir: string }) {
  const t = useT()
  const p = interpolate(t, [s.from, s.to], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const seen = shots.filter((x) => x.k <= s.k && x.k >= s.k - 2)
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#1c120b' }}>
      <div style={{ position: 'absolute', inset: 0, transform: `scale(${1.03 + 0.025 * p})`, transformOrigin: '50% 50%' }}>
        <Img src={staticFile('cons/table.jpg')} style={{ width: W, height: H, display: 'block' }} />
        <Img src={staticFile('cons/cubes.png')} style={{ position: 'absolute', left: 30, top: 40, width: 130, filter: 'drop-shadow(0 6px 8px rgba(0,0,0,0.5))' }} />
        {seen.map((x) => (
          <Napkin key={x.k} k={x.k} pic={x.pic} label={x.label} stamp={x.stamp} money={x.money} from={x.from} dir={dir} now={x.k === s.k} />
        ))}
      </div>
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse at 50% 40%, rgba(255,200,120,0.10), rgba(0,0,0,0) 60%)' }} />
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.6 }} />
    </AbsoluteFill>
  )
}

/** A giant paper price tag dropping in on its string and swinging to rest, a painted picture on it, its label written in
 *  marker along the top, and on key beats a red marker slash across it with the word. */
function Tags({ s, dir }: { s: Extract<Shot, { kind: 'board' }>; dir: string }) {
  const t = useT()
  const clamp = { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' } as const
  const at = t - s.from
  const drop = interpolate(at, [0, 0.35], [-760, 0], { ...clamp, easing: Easing.out(Easing.cubic) })
  const swing = (at < 0 ? 0 : 9 * Math.exp(-2.6 * at) * Math.cos(at * 7.5)) + 0.6 * Math.sin(t * 1.3)
  const p = interpolate(t, [s.from, s.to], [0, 1], clamp)
  const write = (from: number, n: number) => interpolate(t, [from, from + Math.max(0.35, n * 0.045)], [0, 100], clamp)
  const label = s.label ? write(s.from + 0.35, s.label.length) : 0
  const slash = s.stamp ? interpolate(t, [s.from + 0.45, s.from + 0.62], [0, 1], clamp) : 0
  const word = s.stamp ? write(s.from + 0.6, s.stamp.length) : 0
  const tw = 860
  const th = 640
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#140d0b' }}>
      <Img src={staticFile('cons/store.jpg')} style={{ position: 'absolute', inset: -30, width: W + 60, height: H + 60, objectFit: 'cover', filter: 'blur(12px) brightness(0.4)' }} />
      <div style={{ position: 'absolute', left: W / 2, top: -140, width: 0, height: 0, transform: `rotate(${swing}deg) translateY(${drop}px)` }}>
        {/* The string, from above the frame to the tag's eyelet. */}
        <div style={{ position: 'absolute', left: -1.5, top: 0, width: 3, height: 182, background: '#d9cdb6' }} />
        <div style={{ position: 'absolute', left: -tw / 2, top: 168, width: tw, height: th, filter: 'drop-shadow(0 18px 22px rgba(0,0,0,0.55))' }}>
          <div style={{ position: 'absolute', inset: 0, background: '#efe4cc', clipPath: 'polygon(0 12%, 13% 0, 87% 0, 100% 12%, 100% 100%, 0 100%)', boxShadow: 'inset 0 0 50px rgba(140,100,40,0.2)' }}>
            <div style={{ position: 'absolute', left: tw / 2 - 16, top: 12, width: 32, height: 32, borderRadius: 16, background: '#140d0b', boxShadow: '0 0 0 6px #c9a96b' }} />
            {s.label ? (
              <div style={{ position: 'absolute', left: 0, right: 0, top: 54, textAlign: 'center', fontFamily: LIPSTICK, fontSize: 46, color: '#1e1c1a', whiteSpace: 'nowrap', clipPath: `inset(-20px ${100 - label}% -20px -20px)` }}>{s.label}</div>
            ) : null}
            <div style={{ position: 'absolute', left: 26, right: 26, top: 122, bottom: 26, overflow: 'hidden', borderRadius: 6 }}>
              <Img src={staticFile(`${dir}/baked/${s.pic}.jpg`)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${1.02 + 0.04 * p})` }} />
            </div>
            {s.stamp ? (
              <>
                <svg style={{ position: 'absolute', inset: 0, width: tw, height: th, overflow: 'visible' }} viewBox={`0 0 ${tw} ${th}`}>
                  <path d={`M 70 ${th - 110} C 260 ${th - 210}, 560 ${th - 330}, ${tw - 70} ${th - 450}`} fill="none" stroke="#d01f2e" strokeWidth={22} strokeLinecap="round" pathLength={1} strokeDasharray={1} strokeDashoffset={1 - slash} opacity={0.92} />
                </svg>
                <div style={{ position: 'absolute', left: 0, right: 0, top: th / 2 - 30, textAlign: 'center', transform: 'rotate(-12deg)' }}>
                  <span style={{ fontFamily: LIPSTICK, fontSize: s.stamp.length > 9 ? 66 : 88, color: '#d01f2e', letterSpacing: 2, textShadow: '0 0 8px rgba(255,246,236,0.95), 0 0 18px rgba(255,246,236,0.75)', whiteSpace: 'nowrap', display: 'inline-block', clipPath: `inset(-30px ${100 - word}% -30px -30px)` }}>{s.stamp}</span>
                </div>
              </>
            ) : null}
          </div>
        </div>
      </div>
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.55 }} />
    </AbsoluteFill>
  )
}

/** The office's 1950s console television: each shot comes up on the screen with a channel flick, its label running in
 *  on the ticker along the bottom, and on key beats a red market alert across the top. */
function Television({ s, dir }: { s: Extract<Shot, { kind: 'board' }>; dir: string }) {
  const t = useT()
  const frame = useCurrentFrame()
  const clamp = { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' } as const
  const flick = interpolate(t, [s.from - 0.02, s.from + 0.05, s.from + 0.16], [0, 1, 0], clamp)
  const p = interpolate(t, [s.from, s.to], [0, 1], clamp)
  const tick = s.label ? interpolate(t, [s.from + 0.2, s.from + 0.75], [1, 0], { ...clamp, easing: Easing.out(Easing.cubic) }) : 1
  const alertOn = s.stamp ? t >= s.from + 0.45 : false
  const blink = alertOn ? (t < s.from + 0.85 ? (Math.floor((t - s.from - 0.45) * 8) % 2 === 0 ? 1 : 0.25) : 1) : 0
  const sx = 96
  const sy = 44
  const sw = W - 2 * sx
  const sh = 560
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#140f0b' }}>
      <Img src={staticFile('cons/exchange.jpg')} style={{ position: 'absolute', inset: -30, width: W + 60, height: H + 60, objectFit: 'cover', filter: 'blur(14px) brightness(0.35)' }} />
      {/* The cabinet: polished walnut round the screen, a speaker grille and two knobs below. */}
      <div style={{ position: 'absolute', left: 40, top: 14, right: 40, bottom: -20, borderRadius: 26, background: 'linear-gradient(160deg, #6b4126, #3d2414 60%, #2a180d)', boxShadow: '0 24px 50px rgba(0,0,0,0.7), inset 0 2px 0 rgba(255,220,180,0.25)' }} />
      <div style={{ position: 'absolute', left: sx - 14, top: sy - 14, width: sw + 28, height: sh + 28, borderRadius: 46, background: '#1a1410', boxShadow: 'inset 0 0 0 4px #b08a55' }} />
      <div style={{ position: 'absolute', left: sx, top: sy, width: sw, height: sh, borderRadius: 38, overflow: 'hidden', background: '#000' }}>
        <Img src={staticFile(`${dir}/baked/${s.pic}.jpg`)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${1.03 + 0.04 * p})`, filter: 'saturate(0.92) contrast(1.05)' }} />
        {/* The tube: scan lines, a soft glow, darker curved edges. */}
        <div style={{ position: 'absolute', inset: 0, backgroundImage: 'repeating-linear-gradient(0deg, rgba(0,0,0,0.13) 0px, rgba(0,0,0,0.13) 1px, transparent 1px, transparent 3px)' }} />
        <div style={{ position: 'absolute', inset: 0, boxShadow: 'inset 0 0 90px rgba(0,0,0,0.75), inset 0 0 30px rgba(150,200,255,0.10)', borderRadius: 38 }} />
        {s.label ? (
          <div style={{ position: 'absolute', left: 0, right: 0, bottom: 0, height: 62, background: 'rgba(8,18,40,0.88)', borderTop: '2px solid #ffd23f', overflow: 'hidden' }}>
            <div style={{ position: 'absolute', left: 34 + tick * 900, top: 10, fontFamily: TYPE, fontWeight: 700, fontSize: 36, letterSpacing: 2, color: '#ffd23f', whiteSpace: 'nowrap' }}>▲▼ {s.label}</div>
          </div>
        ) : null}
        {alertOn ? (
          <div style={{ position: 'absolute', left: 0, right: 0, top: 34, display: 'flex', justifyContent: 'center', opacity: blink }}>
            <div style={{ background: '#c8102e', color: '#fff', fontFamily: HEAD, fontSize: s.stamp!.length > 9 ? 56 : 72, letterSpacing: 6, padding: '4px 36px', boxShadow: '0 6px 18px rgba(0,0,0,0.5)' }}>{s.stamp}</div>
          </div>
        ) : null}
        {flick > 0 ? <AbsoluteFill style={{ background: `rgba(230,240,255,${0.55 * flick})`, transform: `scaleY(${1 - 0.9 * flick})` }} /> : null}
      </div>
      {/* The speaker grille and the knobs. */}
      <div style={{ position: 'absolute', left: 120, top: sy + sh + 40, width: 560, height: 120, borderRadius: 10, backgroundImage: 'repeating-linear-gradient(90deg, #2a1a10 0px, #2a1a10 6px, #4a2f1c 6px, #4a2f1c 10px)', opacity: 0.9 }} />
      {[760, 880].map((x, k) => (
        <div key={k} style={{ position: 'absolute', left: x, top: sy + sh + 52, width: 74, height: 74, borderRadius: 37, background: 'radial-gradient(circle at 35% 30%, #e8d3a8, #8a6a3a 60%, #4a3418)', boxShadow: '0 6px 10px rgba(0,0,0,0.6)', transform: `rotate(${k === 0 ? 20 + 3 * Math.sin(frame / 50) : -35}deg)` }} />
      ))}
    </AbsoluteFill>
  )
}

/** Where recipe card k lands on Auntie's table: near the middle, each a little off and crooked, so they pile up. */
function cardAt(k: number) {
  return { x: W / 2 + (random(`cx${k}`) - 0.5) * 70, y: H / 2 + 6 + (random(`cy${k}`) - 0.5) * 36, r: (random(`cr${k}`) - 0.5) * 7 }
}

/** One recipe card slid onto the table: a painted picture under a handwritten heading, a red ink stamp on key beats. */
function Recipe({ k, pic, label, stamp, from, dir, now }: { k: number; pic: string; label?: string; stamp?: string; from: number; dir: string; now: boolean }) {
  const t = useT()
  const frame = useCurrentFrame()
  const c = cardAt(k)
  const clamp = { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' } as const
  const e = now ? interpolate(t, [from, from + 0.4], [0, 1], { ...clamp, easing: Easing.out(Easing.cubic) }) : 1
  const written = label ? interpolate(t, [from + 0.3, from + 0.3 + Math.max(0.35, label.length * 0.045)], [0, 100], clamp) : 0
  const slam = stamp ? spring({ frame: frame - Math.round((from + 0.45) * FPS), fps: FPS, config: { damping: 13, stiffness: 220 } }) : 0
  return (
    <div style={{ position: 'absolute', left: c.x + (1 - e) * 640, top: c.y - (1 - e) * 60, width: 880, height: 640, transform: `translate(-50%, -50%) rotate(${c.r + (1 - e) * 10}deg)`, background: '#f4ecd8', borderRadius: 10, boxShadow: '0 14px 24px rgba(0,0,0,0.5), inset 0 0 40px rgba(150,110,50,0.18)', filter: now ? undefined : 'brightness(0.7)' }}>
      {/* The card's printed rules: a red line under the heading, faint blue lines behind it. */}
      <div style={{ position: 'absolute', left: 0, right: 0, top: 88, height: 3, background: '#c0473a', opacity: 0.8 }} />
      <div style={{ position: 'absolute', left: 0, right: 0, top: 30, height: 56, backgroundImage: 'linear-gradient(transparent 27px, rgba(70,110,170,0.25) 28px)', backgroundSize: '100% 28px' }} />
      {label ? (
        <div style={{ position: 'absolute', left: 30, top: 14, fontFamily: HAND, fontWeight: 700, fontSize: 58, lineHeight: 1.1, color: '#22315e', whiteSpace: 'nowrap', clipPath: `inset(-20px ${100 - written}% -20px -20px)` }}>{label}</div>
      ) : null}
      <div style={{ position: 'absolute', left: 24, right: 24, top: 104, bottom: 24, overflow: 'hidden', borderRadius: 4 }}>
        <Img src={staticFile(`${dir}/baked/${pic}.jpg`)} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
      </div>
      {stamp && t >= from + 0.45 ? (
        <div style={{ position: 'absolute', right: 34, bottom: 40, transform: `rotate(-12deg) scale(${interpolate(slam, [0, 1], [2.3, 1])})`, opacity: interpolate(slam, [0, 0.3], [0, 0.88], { extrapolateRight: 'clamp' }), border: '7px double #b3121b', borderRadius: 14, padding: '6px 22px', fontFamily: HEAD, fontSize: stamp.length > 8 ? 46 : 60, letterSpacing: 4, color: '#b3121b', background: 'rgba(244,236,216,0.35)' }}>{stamp}</div>
      ) : null}
    </div>
  )
}

/** Auntie's kitchen table seen from above: each shot a recipe card slid onto the pile. */
function Cards({ s, shots, dir }: { s: Extract<Shot, { kind: 'board' }>; shots: Extract<Shot, { kind: 'board' }>[]; dir: string }) {
  const t = useT()
  const p = interpolate(t, [s.from, s.to], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const seen = shots.filter((x) => x.k <= s.k && x.k >= s.k - 2)
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#1c120b' }}>
      <div style={{ position: 'absolute', inset: 0, transform: `scale(${1.02 + 0.02 * p})`, transformOrigin: '50% 50%' }}>
        <Img src={staticFile('cons/table.jpg')} style={{ width: W, height: H, display: 'block' }} />
        {seen.map((x) => (
          <Recipe key={x.k} k={x.k} pic={x.pic} label={x.label} stamp={x.stamp} from={x.from} dir={dir} now={x.k === s.k} />
        ))}
      </div>
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse at 50% 35%, rgba(255,200,120,0.10), rgba(0,0,0,0) 60%)' }} />
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.55 }} />
    </AbsoluteFill>
  )
}

/** The gym's chalkboard: each shot wiped on with the eraser over the last drawing, its label chalked on letter by
 *  letter, and a key word written in red chalk and ringed. */
function Chalk({ s, shots, dir }: { s: Extract<Shot, { kind: 'board' }>; shots: Extract<Shot, { kind: 'board' }>[]; dir: string }) {
  const t = useT()
  const prev = shots.find((x) => x.k === s.k - 1)
  const e = s.k === 0 ? 1 : interpolate(t, [s.from, s.from + 0.5], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.inOut(Easing.cubic) })
  const p = interpolate(t, [s.from, s.to], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const writes = (text: string, at: number) => text.slice(0, Math.floor(text.length * interpolate(t, [at, at + text.length * 0.04], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })))
  const label = s.label ? writes(s.label, s.from + 0.45) : ''
  const stamp = s.stamp ? writes(s.stamp, s.from + 0.55) : ''
  const ring = s.stamp ? interpolate(t, [s.from + 0.55 + s.stamp.length * 0.04, s.from + 0.95 + s.stamp.length * 0.04], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.quad) }) : 0
  const board = (pic: string) => <Img src={staticFile(`${dir}/baked/${pic}.jpg`)} style={{ position: 'absolute', inset: 0, width: W, height: H, objectFit: 'cover' }} />
  const chalky = { fontFamily: CHALKED, fontWeight: 700, color: 'rgba(240,240,232,0.93)', textShadow: '0 0 3px rgba(255,255,255,0.35), 1px 1px 0 rgba(0,0,0,0.25)' } as const
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#1d2420' }}>
      <div style={{ position: 'absolute', inset: 0, transform: `scale(${1.02 + 0.03 * p})`, transformOrigin: '50% 45%' }}>
        {prev && e < 1 ? board(prev.pic) : null}
        {/* The new drawing appears behind the eraser as it sweeps across. */}
        <div style={{ position: 'absolute', inset: 0, clipPath: `inset(0 ${(1 - e) * 100}% 0 0)` }}>{board(s.pic)}</div>
        {e > 0 && e < 1 ? (
          <div style={{ position: 'absolute', top: 0, bottom: 0, left: `calc(${e * 100}% - 70px)`, width: 140, background: 'linear-gradient(90deg, rgba(230,230,220,0) 0%, rgba(230,230,220,0.28) 45%, rgba(230,230,220,0.08) 100%)', filter: 'blur(6px)' }} />
        ) : null}
        {label ? <div style={{ ...chalky, position: 'absolute', left: 56, bottom: 36, fontSize: 52, letterSpacing: 1 }}>{label}</div> : null}
        {stamp ? (
          <div style={{ position: 'absolute', right: 70, top: 46, padding: '10px 34px', transform: 'rotate(-6deg)' }}>
            <div style={{ ...chalky, color: 'rgba(232,82,70,0.95)', fontSize: 64, letterSpacing: 2 }}>{stamp}</div>
            <svg style={{ position: 'absolute', inset: -8, overflow: 'visible' }} width="100%" height="100%" viewBox="0 0 100 100" preserveAspectRatio="none">
              <ellipse cx="50" cy="52" rx="52" ry="50" fill="none" stroke="rgba(232,82,70,0.9)" strokeWidth="2.2" vectorEffect="non-scaling-stroke" pathLength={1} strokeDasharray="1" strokeDashoffset={1 - ring} style={{ strokeWidth: 5 }} />
            </svg>
          </div>
        ) : null}
      </div>
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.5 }} />
    </AbsoluteFill>
  )
}

/** A star's ten points, for the gold badge. */
function starPoints(cx: number, cy: number, r: number) {
  return Array.from({ length: 10 }, (_, k) => {
    const rr = k % 2 === 0 ? r : r * 0.45
    const a = Math.PI / 2 + (k * Math.PI) / 5
    return `${cx + rr * Math.cos(a)},${cy - rr * Math.sin(a)}`
  }).join(' ')
}

/** The slide projector in the dark: each shot a new colour slide in its frame, the clack of the change a blink of
 *  dark, the caption typed on the frame, and a gold star badge slammed on the key beats. */
function Slides({ s, dir }: { s: Extract<Shot, { kind: 'board' }>; dir: string }) {
  const t = useT()
  const frame = useCurrentFrame()
  const blink = interpolate(t, [s.from - 0.02, s.from + 0.06, s.from + 0.16], [0, 0.85, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const shove = interpolate(t, [s.from, s.from + 0.18], [-36, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic) })
  const p = interpolate(t, [s.from, s.to], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  const caption = s.label ? s.label.slice(0, Math.floor(s.label.length * interpolate(t, [s.from + 0.3, s.from + 0.3 + s.label.length * 0.035], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }))) : ''
  const slam = s.stamp ? spring({ frame: frame - Math.round((s.from + 0.45) * FPS), fps: FPS, config: { damping: 12, stiffness: 210 } }) : 0
  const flicker = 0.04 * random(`sf${Math.floor(frame / 2)}`)
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#0e0c0b' }}>
      <div style={{ position: 'absolute', left: 60, top: 40, width: W - 120, height: H - 80, background: '#dcd6cb', boxShadow: '0 0 80px rgba(255,236,200,0.18)', transform: `translateX(${shove}px)` }}>
        <div style={{ position: 'absolute', left: 26, top: 26, right: 26, bottom: 86, overflow: 'hidden' }}>
          <Img src={staticFile(`${dir}/baked/${s.pic}.jpg`)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${1.02 + 0.04 * p})` }} />
        </div>
        <div style={{ position: 'absolute', left: 30, bottom: 24, fontFamily: TYPE, fontWeight: 700, fontSize: 34, letterSpacing: 2, color: '#2d2622' }}>{caption}</div>
        {s.stamp && t >= s.from + 0.45 ? (
          <svg width={330} height={330} viewBox="0 0 330 330" style={{ position: 'absolute', right: 6, top: 0, overflow: 'visible', transform: `rotate(-10deg) scale(${interpolate(slam, [0, 1], [2.3, 1])})`, opacity: interpolate(slam, [0, 0.25], [0, 1], { extrapolateRight: 'clamp' }), filter: 'drop-shadow(0 10px 14px rgba(0,0,0,0.55))' }}>
            <polygon points={starPoints(165, 172, 160)} fill="#f6c430" stroke="#96640a" strokeWidth={6} strokeLinejoin="round" />
            <text x={165} y={190} textAnchor="middle" fontFamily={HEAD} fontSize={s.stamp.length > 7 ? 30 : 40} letterSpacing={2} fill="#7a1414">{s.stamp}</text>
          </svg>
        ) : null}
      </div>
      {/* The projector's light: warm in the middle, falling away, a little dust in the beam. */}
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse at 50% 45%, rgba(255,236,200,0.10), rgba(0,0,0,0) 60%)', opacity: 1 - flicker }} />
      <Img src={staticFile('cons/vignette.png')} style={{ position: 'absolute', inset: 0, width: W, height: H, opacity: 0.75 }} />
      {blink > 0 ? <AbsoluteFill style={{ background: '#000', opacity: blink }} /> : null}
    </AbsoluteFill>
  )
}

// The vanity mirror: its frame, the glass inside it, and the marble counter under it (where Lumina's mark sits).
const MF = { x: 40, y: 22, w: W - 80, h: 680 }
const GLASS = 34
const BULBS = [
  ...Array.from({ length: 10 }, (_, k) => [MF.x + 17 + ((MF.w - 34) * k) / 9, MF.y + 17]),
  ...Array.from({ length: 10 }, (_, k) => [MF.x + 17 + ((MF.w - 34) * k) / 9, MF.y + MF.h - 17]),
  ...Array.from({ length: 5 }, (_, k) => [MF.x + 17, MF.y + 17 + ((MF.h - 34) * (k + 1)) / 6]),
  ...Array.from({ length: 5 }, (_, k) => [MF.x + MF.w - 17, MF.y + 17 + ((MF.h - 34) * (k + 1)) / 6]),
]

/** The parlour's bulb-lit vanity mirror: each shot a new painted picture surfacing in the glass with a glint across
 *  it, its label written along the bottom in red lipstick, and on the key beats a word written large and circled. */
function Mirror({ s, shots, dir }: { s: Extract<Shot, { kind: 'board' }>; shots: Extract<Shot, { kind: 'board' }>[]; dir: string }) {
  const t = useT()
  const frame = useCurrentFrame()
  const prev = shots[shots.indexOf(s) - 1]
  const clamp = { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' } as const
  const fade = interpolate(t, [s.from, s.from + 0.22], [0, 1], clamp)
  const p = interpolate(t, [s.from, s.to], [0, 1], clamp)
  const glint = interpolate(t, [s.from, s.from + 0.6], [-0.4, 1.4], { ...clamp, easing: Easing.inOut(Easing.cubic) })
  const write = (at: number, n: number) => interpolate(t, [at, at + Math.max(0.35, n * 0.045)], [0, 100], clamp)
  const label = s.label ? write(s.from + 0.3, s.label.length) : 0
  const word = s.stamp ? write(s.from + 0.45, s.stamp.length) : 0
  const ring = s.stamp ? interpolate(t, [s.from + 0.45 + Math.max(0.35, s.stamp.length * 0.045), s.from + 1.0 + s.stamp.length * 0.045], [0, 1], clamp) : 0
  const gw = MF.w - 2 * GLASS
  const gh = MF.h - 2 * GLASS
  const pic = (name: string, o: number, scale: number) => (
    <Img src={staticFile(`${dir}/baked/${name}.jpg`)} style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', opacity: o, transform: `scale(${scale})` }} />
  )
  const ink = { fontFamily: LIPSTICK, color: '#c4162c', textShadow: '0 0 6px rgba(255,246,236,0.9), 0 0 14px rgba(255,246,236,0.65), 1px 2px 3px rgba(0,0,0,0.3)' } as const
  return (
    <AbsoluteFill style={{ overflow: 'hidden', background: '#120c0c' }}>
      <Img src={staticFile('cons/parlour.jpg')} style={{ position: 'absolute', inset: -30, width: W + 60, height: H + 60, objectFit: 'cover', filter: 'blur(14px) brightness(0.42)' }} />
      {/* The marble counter under the mirror. */}
      <div style={{ position: 'absolute', left: 0, right: 0, top: MF.y + MF.h + 14, bottom: 0, background: 'linear-gradient(180deg, #e9e2da 0%, #bfb5aa 18%, #8f857c 100%)', boxShadow: 'inset 0 3px 0 rgba(255,255,255,0.7), 0 -6px 18px rgba(0,0,0,0.5)' }} />
      <div style={{ position: 'absolute', left: MF.x, top: MF.y, width: MF.w, height: MF.h, borderRadius: 26, background: '#2a1f1b', border: '5px solid #c9a05c', boxShadow: '0 20px 40px rgba(0,0,0,0.6), inset 0 0 0 12px #2a1f1b, inset 0 0 0 14px #96703c' }}>
        <div style={{ position: 'absolute', left: GLASS - 5, top: GLASS - 5, width: gw, height: gh, borderRadius: 12, overflow: 'hidden', background: '#000' }}>
          {prev && fade < 1 ? pic(prev.pic, 1, 1.06) : null}
          {pic(s.pic, fade, 1.02 + 0.04 * p)}
          {/* The glass: a faint fixed sheen, a glint sweeping across as the picture surfaces, darker edges. */}
          <div style={{ position: 'absolute', inset: 0, background: 'linear-gradient(115deg, rgba(255,250,240,0) 52%, rgba(255,250,240,0.10) 58%, rgba(255,250,240,0) 64%, rgba(255,250,240,0.07) 70%, rgba(255,250,240,0) 73%)' }} />
          <div style={{ position: 'absolute', top: -60, bottom: -60, width: 220, left: `${glint * 100}%`, transform: 'translateX(-50%) skewX(-18deg)', background: 'linear-gradient(90deg, rgba(255,255,255,0), rgba(255,250,235,0.28), rgba(255,255,255,0))' }} />
          <div style={{ position: 'absolute', inset: 0, boxShadow: 'inset 0 0 90px rgba(0,0,0,0.55)' }} />
          {s.label ? (
            <div style={{ ...ink, position: 'absolute', left: 30, bottom: 22, fontSize: 50, letterSpacing: 1, transform: 'rotate(-2deg)', transformOrigin: '0 100%', clipPath: `inset(-20px ${100 - label}% -20px -20px)`, whiteSpace: 'nowrap' }}>{s.label}</div>
          ) : null}
          {s.stamp ? (
            <div style={{ position: 'absolute', right: 40, top: 34, transform: 'rotate(-6deg)' }}>
              <div style={{ ...ink, fontSize: s.stamp.length > 8 ? 72 : 92, letterSpacing: 2, padding: '18px 54px', clipPath: `inset(-30px ${100 - word}% -30px -30px)`, whiteSpace: 'nowrap' }}>{s.stamp}</div>
              <svg style={{ position: 'absolute', inset: -6, width: 'calc(100% + 12px)', height: 'calc(100% + 12px)', overflow: 'visible' }} viewBox="0 0 100 100" preserveAspectRatio="none">
                <path d="M 8 38 C 4 12, 60 2, 90 18 C 104 30, 98 80, 60 94 C 26 104, -2 80, 4 52 C 6 40, 20 26, 34 20" fill="none" stroke="#c4162c" strokeOpacity={0.9} strokeWidth={2.4} vectorEffect="non-scaling-stroke" strokeLinecap="round" pathLength={1} strokeDasharray={1} strokeDashoffset={1 - ring} style={{ strokeWidth: 9 }} />
              </svg>
            </div>
          ) : null}
        </div>
        {BULBS.map(([x = 0, y = 0], k) => {
          const flicker = 0.9 + 0.1 * random(`b${k}-${Math.floor(frame / 3)}`)
          return (
            <div key={k} style={{ position: 'absolute', left: x - MF.x - 11, top: y - MF.y - 11, width: 22, height: 22, borderRadius: 11, background: '#fff4da', border: '2px solid #d6aa60', boxShadow: `0 0 ${22 * flicker}px ${8 * flicker}px rgba(255,214,150,0.45)` }} />
          )
        })}
      </div>
    </AbsoluteFill>
  )
}

/** The words being said, the one being said in yellow, and the subtitle under them. */
function Captions({ groups, subtitles }: { groups: Group[]; subtitles: Sub[] }) {
  const t = useT()
  const g = groups.find((x) => x.from <= t && t < x.to)
  const sub = subtitles.find((x) => x.from <= t && t < x.to)
  return (
    <div style={{ position: 'absolute', left: 60, right: SAFE_RIGHT, top: TOP + H + 30, maxHeight: SAFE_BOTTOM - (TOP + H + 30), display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }}>
      {g ? (
        <div style={{ fontFamily: CAP, fontWeight: 800, fontSize: 58, lineHeight: 1.12, textTransform: 'uppercase', color: '#fff', WebkitTextStroke: '11px #000', paintOrder: 'stroke fill' }}>
          {g.words.map((w, i) => (
            <span key={i} style={{ color: w.start <= t + 0.02 && t < (g.words[i + 1]?.start ?? w.end + 0.15) ? '#ffd31a' : '#fff' }}>
              {w.w}
              {i < g.words.length - 1 ? ' ' : ''}
            </span>
          ))}
        </div>
      ) : null}
      {sub ? (
        <div style={{ marginTop: 10, fontFamily: MY, fontWeight: 700, fontSize: 42, lineHeight: 1.62, color: '#fff', opacity: 0.88, WebkitTextStroke: '8px #000', paintOrder: 'stroke fill' }}>
          {/* Chrome breaks Burmese inside words, so each phrase between spaces is kept whole. */}
          {sub.text.split(' ').map((piece, i) => (
            <span key={i} style={{ display: 'inline-block', whiteSpace: 'nowrap', marginRight: '0.28em' }}>
              {piece}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  )
}

export function Con({ shots = [], groups = [], subtitles = [], clips = [], cuts = [], stamps = [], coins = [], office = [], music = 0, length = 1, dir = '', title = '', number = 1, show = EP1 }: ConProps) {
  const t = useT()
  const { fps } = useVideoConfig()
  outfit = show.panda
  const f = (sec: number) => Math.round(sec * fps)
  const s = shots.find((x) => x.from <= t && t < x.to) ?? shots[shots.length - 1]
  const board = shots.filter((x): x is Extract<Shot, { kind: 'board' }> => x.kind === 'board')
  const end = interpolate(t, [length - 0.9, length], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
  return (
    <AbsoluteFill style={{ background: '#0a0807' }}>
      <div style={{ position: 'absolute', top: 168, left: 0, right: 0, textAlign: 'center', color: '#f3ece0' }}>
        <div style={{ fontFamily: HEAD, fontSize: 112, lineHeight: 1, letterSpacing: 3 }}>THE LONG CON</div>
        <div style={{ fontFamily: CAP, fontWeight: 800, fontStyle: 'italic', fontSize: 34, color: '#bdb3a4', marginTop: 10 }}>every &ldquo;fact&rdquo; has a boss</div>
        <div style={{ fontFamily: CAP, fontWeight: 800, fontSize: 24, letterSpacing: 4, color: '#d9a441', marginTop: 12, textTransform: 'uppercase' }}>
          {number ? `Ep. ${number} · ` : ''}
          {title}
        </div>
      </div>
      <div style={{ position: 'absolute', top: TOP, left: 0, width: W, height: H, overflow: 'hidden', opacity: end }}>
        {s?.kind === 'office' ? <Office s={s} show={show} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'board' ? <Board s={s} shots={board} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'table' ? <Table s={s} shots={board} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'chalk' ? <Chalk s={s} shots={board} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'slides' ? <Slides s={s} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'mirror' ? <Mirror s={s} shots={board} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'cards' ? <Cards s={s} shots={board} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'tv' ? <Television s={s} dir={dir} /> : null}
        {s?.kind === 'board' && show.device === 'tags' ? <Tags s={s} dir={dir} /> : null}
        {cuts.map((c) => {
          // A quick dip through black between the office and the board.
          const d = interpolate(t, [c - 0.12, c + 0.05, c + 0.3], [0, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
          return d > 0 ? <AbsoluteFill key={c} style={{ background: '#000', opacity: d }} /> : null
        })}
      </div>
      <Captions groups={groups} subtitles={subtitles} />
      {/* Lumina's mark bottom right, as every Lumina export has it, but inside what TikTok leaves visible: at the
          foot of the picture, just left of its buttons, above its description. */}
      <Img src={staticFile('brand/lumina-mark.png')} style={{ position: 'absolute', right: SAFE_RIGHT + 6, top: TOP + H - 64 - 22, width: 225, filter: 'drop-shadow(0 2px 6px rgba(0,0,0,0.85))' }} />

      {clips.map((c, k) => (
        <Sequence key={`v${k}`} from={f(c.from)} durationInFrames={f(c.to - c.from)}>
          <Audio src={staticFile(c.src)} />
        </Sequence>
      ))}
      {office.map(([a, b], k) => (
        <Sequence key={`r${k}`} from={f(a)} durationInFrames={Math.max(1, f(b - a))}>
          <Audio src={staticFile(AMBIENCE[show.room])} loop volume={(fr) => (show.room === 'diner' ? 0.14 : 0.09) * interpolate(fr / fps, [0, 0.3, b - a - 0.3, b - a], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })} />
        </Sequence>
      ))}
      {cuts.map((c, k) => (
        <Sequence key={`w${k}`} from={Math.max(0, f(c - 0.15))} durationInFrames={f(1)}>
          <Audio src={staticFile('cons/whoosh.mp3')} volume={0.35} />
        </Sequence>
      ))}
      {show.device !== 'board'
        ? board.map((x, k) => (
            <Sequence key={`n${k}`} from={Math.max(0, f(x.from))} durationInFrames={f(1)}>
              <Audio src={staticFile({ table: 'cons/napkin.mp3', chalk: 'cons/eraser.mp3', slides: 'cons/slide.mp3', mirror: 'cons/shimmer.mp3', cards: 'cons/napkin.mp3', tv: 'cons/tvclick.mp3', tags: 'cons/tag.mp3' }[show.device as 'table'])} volume={show.device === 'table' || show.device === 'cards' ? 0.4 : 0.3} />
            </Sequence>
          ))
        : null}
      {coins.map((c, k) => (
        <Sequence key={`c${k}`} from={f(c)} durationInFrames={f(1)}>
          <Audio src={staticFile('cons/coins.mp3')} volume={0.45} />
        </Sequence>
      ))}
      {stamps.map((c, k) => (
        <Sequence key={`s${k}`} from={f(c)} durationInFrames={f(1)}>
          <Audio src={staticFile({ chalk: 'cons/chalk.mp3', mirror: 'cons/lipstick.mp3', tv: 'cons/alert.mp3', tags: 'cons/marker.mp3' }[show.device as 'chalk'] ?? 'cons/stamp.mp3')} volume={0.5} />
        </Sequence>
      ))}
      {Array.from({ length: music }, (_, i) => i + 1).map((n) => {
        const from = (n - 1) * (CLIP - FADE)
        if (from >= length) return null
        const last = n === music || n * (CLIP - FADE) >= length
        return (
          <Sequence key={`m${n}`} from={f(from)} durationInFrames={f(Math.min(CLIP, length - from))}>
            <Audio
              src={staticFile(`${dir}/music${n}.mp3`)}
              volume={(fr) => {
                const at = fr / fps
                const edge = interpolate(at, [0, n === 1 ? 0.01 : FADE, CLIP - FADE, CLIP], [n === 1 ? 1 : 0, 1, 1, last ? 1 : 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
                return 0.16 * edge * end
              }}
            />
          </Sequence>
        )
      })}
    </AbsoluteFill>
  )
}

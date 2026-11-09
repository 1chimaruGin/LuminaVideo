/**
 * What each task asks for, what it costs, and how its progress reads — the task page's words and sums, with no React.
 * Moved here from the old brief screen so the tests beside this can pin them.
 *
 * Every rule has to agree with the server, or the creator meets a refusal they could not have predicted: which files a
 * task accepts, what it charges for, and the steps it runs (`domain/recipes.py`).
 */
import type { PhaseOut, TariffOut } from '@lumina/client'

/** The five tasks that start from the creator's own video or script, by the server's lane id. */
export type Lane = 'subtitle_only' | 'dub' | 'recap' | 'clip_long_video' | 'narrate'
export const LANES: readonly Lane[] = [
  'subtitle_only',
  'dub',
  'recap',
  'clip_long_video',
  'narrate',
]
export const isLane = (id: string): id is Lane => (LANES as readonly string[]).includes(id)

/** "Work it out from the audio" — must match `transcribe.AUTO` on the server. */
export const AUTO = 'auto'

/** Who tells a recap (`intelligence.recap.Narrator`). */
export type Teller = 'third' | 'first' | 'retell' | 'voiced'
export const TELLERS: { id: Teller; name: string; hint: string; writing: string }[] = [
  {
    id: 'third',
    name: 'A storyteller',
    hint: 'Third person',
    writing: 'As a storyteller tells it',
  },
  {
    id: 'first',
    name: 'The main character',
    hint: 'First person, “I”',
    writing: 'As the main character tells it',
  },
  {
    id: 'retell',
    name: 'A fast retell',
    hint: 'Acts the dialogue out, fast',
    writing: 'Acting it out, fast',
  },
  {
    id: 'voiced',
    name: 'One voice for everyone',
    hint: 'Each character’s own lines',
    writing: 'Voicing every character',
  },
]

/** How a recap looks at the video: stills, or the whole of it watched, sound and all. */
export type Look = 'frames' | 'watch'
export const LOOKS: { id: Look; name: string; hint: string }[] = [
  { id: 'frames', name: 'Dialogue and stills', hint: 'What is said, and stills from each scene' },
  //: Said where it is chosen: this is the one step that sends the video itself to Google.
  {
    id: 'watch',
    name: 'Watching the video',
    hint: 'Every second, with its sound, by Google Gemini',
  },
]

/** A task's own words on its page. */
export type LaneCopy = {
  /** The form's heading and the line under it. */
  head: string
  lede: string
  /** The target language's label, on the tasks that start from a video. */
  into?: string
  /** The form's button. */
  go: string
  /** "How it works", four steps. */
  how: [string, string][]
  /** The working card: its heading while working, once done, and the bar's button that opens what is next. */
  working: string
  done: string
  next: string
}

export const COPY: Record<Lane, LaneCopy> = {
  subtitle_only: {
    head: 'Your video',
    lede: 'Lumina listens, writes the captions, and you check them.',
    into: 'Captions in',
    go: 'Start listening',
    how: [
      ['Listen', 'Every word, and the moment it is said.'],
      [
        'Check',
        'Fix a word by typing it. Reading speed is judged for your language, not for English.',
      ],
      ['Style', 'Pick a caption look, drag it on the picture, blur old subtitles.'],
      ['Export', 'Vertical, square or wide, with a caption to post it with.'],
    ],
    working: 'Listening to your video',
    done: 'Every word heard',
    next: 'Check the words',
  },
  dub: {
    head: 'The video to dub',
    lede: 'Lumina listens, translates, then speaks it in the voice you pick.',
    into: 'Dub into',
    go: 'Listen and translate',
    how: [
      ['Listen', 'What was said, and when, line by line.'],
      ['Translate', 'Each line keeps what it means. Names stay the same in every episode.'],
      ['Voice', 'A voice that fits each line’s time. Nothing is voiced until you have read it.'],
      ['Mix', 'Your own sound goes quiet under the voice; music stays.'],
    ],
    working: 'Listening and translating',
    done: 'Heard and translated',
    next: 'Check the words',
  },
  recap: {
    head: 'The video to recap',
    lede: 'Lumina watches it, writes the story, and reads it over the picture.',
    into: 'Recap spoken in',
    go: 'Write the recap',
    how: [
      ['Watch', 'The whole video: who is in it and what happens.'],
      ['Write', 'A recap in your language, in the gaps between the film’s own best lines.'],
      ['You check', 'Every word you fix is free. The voice is made after.'],
      ['Voice', 'One storyteller, or the main character saying “I”.'],
    ],
    working: 'Watching and writing the recap',
    done: 'The recap is written',
    next: 'Check the recap',
  },
  clip_long_video: {
    head: 'The long video',
    lede: 'Lumina finds the moments worth posting. You choose which.',
    into: 'Captions in',
    go: 'Find the moments',
    how: [
      ['Listen', 'The whole video, for claims, stories, laughs and lists.'],
      ['Score', 'Each moment gets a score and the reason for it.'],
      ['Pick', 'Tick the ones you want and watch them back to back.'],
      ['Edit', 'Each becomes a vertical clip with captions, ready to post.'],
    ],
    working: 'Finding the moments',
    done: 'The moments are found',
    next: 'See the moments',
  },
  narrate: {
    head: 'Your script',
    lede: 'Write or paste it. It is read word for word; the language is worked out from the script.',
    go: 'Match pictures to the words',
    how: [
      ['Script', 'Read out word for word. Nothing is rewritten.'],
      ['Pictures', 'Your photos and clips, each under the line it suits. Swap any of them.'],
      ['Voice', 'Pick a voice, or your own. Each line sets how long its picture stays.'],
      ['Export', 'Captions on, in the shape you post.'],
    ],
    working: 'Reading your script',
    done: 'Your lines are ready',
    next: 'Check the words',
  },
}

/** Narrate takes a script and, optionally, pictures and clips; every other task takes one video. */
export const ACCEPTS: Record<Lane, string> = {
  subtitle_only: 'video/*',
  dub: 'video/*',
  recap: 'video/*',
  clip_long_video: 'video/*',
  narrate: 'image/*,video/*',
}
export const scripted = (lane: Lane) => lane === 'narrate'

/** Whether a file is one the picker's `accept` would have offered — `accept` is only a hint to the browser. */
export function accepts(file: { type: string }, accept: string): boolean {
  return accept
    .split(',')
    .some((a) => (a.endsWith('/*') ? file.type.startsWith(a.slice(0, -1)) : file.type === a))
}

/** A subtitle file, by its name: "All files" in the picker lets a video through, which would be read as captions. */
export const isSubtitleFile = (name: string) => /\.(srt|vtt|txt)$/i.test(name)

/**
 * How many lines a script will be read as — the server's `split_sentences`: the creator's own line breaks, then a cut
 * after every sentence end.
 */
export function scriptLines(text: string): number {
  return text
    .split('\n')
    .flatMap((block) => block.split(/(?<=[.!?…。！？။])/))
    .filter((line) => /[\p{L}\p{N}]/u.test(line)).length
}

/** What the form has been given, as far as the price is concerned. */
export type Given = {
  /** How long the picked video runs, once read off the file; null while unknown or for a video already uploaded. */
  length: number | null
  /** A subtitle file is read instead of listening, which costs nothing. */
  words: boolean
  spoken: string
  into: string
  look: Look
}

/**
 * What pressing the button will cost: `sure` credits, and `maybe` more when the spoken language is still to be heard
 * (it is translated only if it turns out not to be the target). Null until the price list arrives.
 */
export function estimate(
  lane: Lane,
  t: TariffOut | undefined,
  g: Given,
): { sure: number; maybe: number } | null {
  if (!t) return null
  const over = (ms: number) => Math.max(0, Math.ceil((ms - t.included_minutes * 60_000) / 60_000))
  let sure = 0
  let maybe = 0
  if (lane === 'narrate') return { sure: t.write_script, maybe: 0 }
  if (g.length === null) return { sure, maybe }
  if (!g.words) sure += over(g.length) * t.listen_per_minute
  if (lane === 'clip_long_video') sure += t.find_moments
  if (lane === 'recap') {
    //: Written in its own language, so never translated; charged from the first minute.
    sure +=
      Math.max(1, Math.ceil(g.length / 60_000)) *
      (t.recap_per_minute + (g.look === 'watch' ? t.recap_watch_per_minute : 0))
  } else {
    const translating = over(g.length) * t.translate_per_minute
    if (g.spoken === AUTO) maybe += translating
    else if (g.spoken !== g.into) sure += translating
  }
  return { sure, maybe }
}

/** The estimate in words — "About 4 credits for this step", a range while the language is unknown. */
export function priceLine(
  lane: Lane,
  t: TariffOut | undefined,
  price: { sure: number; maybe: number } | null,
  known: boolean,
): string {
  if (price && (price.sure || price.maybe)) {
    const credits = price.maybe ? `${price.sure}–${price.sure + price.maybe}` : `${price.sure}`
    return `About ${credits} credits for this step`
  }
  return known ? 'Nothing to pay for this step' : rates(lane, t)
}

/** The price list in words, for the form before a file says how long it is. Empty until the list arrives. */
export function rates(lane: Lane, t: TariffOut | undefined): string {
  if (!t) return ''
  const first = `First ${t.included_minutes} minutes included`
  const per = (n: number) => `${n} ${n === 1 ? 'credit' : 'credits'} a minute`
  switch (lane) {
    case 'recap':
      return `About ${per(t.recap_per_minute)} to write · voice priced when you pick it`
    case 'dub':
      return `${first} · then ${per(t.listen_per_minute + t.translate_per_minute)} · voice priced when you pick it`
    case 'clip_long_video':
      return `${t.find_moments} credits to find the moments · ${first.toLowerCase()}, then ${t.listen_per_minute} a minute`
    case 'narrate':
      return `${t.write_script} credits to match pictures · voice priced when you pick it`
    default:
      return `${first} · then ${per(t.listen_per_minute)}`
  }
}

/** One row of the working card. */
export type StepAt = 'done' | 'now' | 'todo' | 'failed'
export type WorkStep = { name: string; note: string; at: StepAt }

/** Each task's preparing steps as `domain/recipes.py` lists them — shown, waiting, only until the project exists. */
const PREPARES: Record<Lane, string[]> = {
  dub: ['audio', 'transcribe', 'plan', 'translate'],
  narrate: ['write', 'plan', 'pictures', 'translate'],
  recap: ['audio', 'transcribe', 'write', 'plan'],
  clip_long_video: ['audio', 'transcribe', 'analyze', 'plan', 'translate'],
  subtitle_only: ['audio', 'transcribe', 'plan', 'translate'],
}

//: When two steps share a row, the row is as far along as the less finished of them.
const BEHIND: Record<StepAt, number> = { done: 0, todo: 1, now: 2, failed: 3 }

/** What the working card knows about what was sent. */
export type Sent = {
  phase: 'sending' | 'working'
  preparation: PhaseOut | null
  /** The video or the pictures being uploaded: a name and a size each. */
  file: { name: string; size: number } | null
  shots: { size: number }[]
  /** A video already uploaded, by its title. */
  reused: string | null
  /** The subtitle file's name, when one was given. */
  words: string | null
  script: string
  /** The spoken language's name, or null while it is still to be worked out. */
  spoken: string | null
  into: string
  translating: boolean
  narrator: Teller
}

/**
 * The steps up to the check, as the creator thinks of them.
 *
 * The server's steps in words a person would name — "Listening", not `transcribe`. A step nobody would name on its own
 * (laying out a dub's lines, translating a video that is not a translation) shares the row before it, which is done
 * only once both are. Only the upload is watched from here; every later row is as the server reports it.
 */
export function workSteps(lane: Lane, w: Sent): WorkStep[] {
  const listen: [string, string] = w.words
    ? ['Reading your subtitle file', w.words]
    : ['Listening', w.spoken ?? 'Working out the language']
  const lines = scriptLines(w.script)
  const named = (stage: string): [string, string] | null => {
    switch (stage) {
      case 'audio':
        return lane === 'recap' && !w.words
          ? ['Watching and listening', w.spoken ?? 'Working out the language']
          : listen
      case 'analyze':
        return ['Finding the moments', 'The parts worth posting']
      case 'write':
        return lane === 'recap'
          ? [
              'Writing the story',
              TELLERS.find((t) => t.id === w.narrator)?.writing ?? 'As a storyteller tells it',
            ]
          : ['Reading your script', `${lines} ${lines === 1 ? 'line' : 'lines'}`]
      case 'plan':
        return lane === 'subtitle_only'
          ? ['Timing the lines', 'Split so they are easy to read']
          : null
      case 'pictures':
        return w.shots.length || w.reused
          ? ['Matching pictures', 'Each under the line it suits']
          : ['Setting your lines', 'Over a styled background']
      case 'translate':
        return w.translating
          ? [
              `Translating to ${w.into}`,
              w.spoken
                ? 'Line by line, for you to read first'
                : `Only if it is not already in ${w.into}`,
            ]
          : null
      default:
        return null
    }
  }
  const server: { stage: string; at: StepAt }[] =
    w.preparation?.steps.map((step) => ({ stage: step.stage, at: step.state })) ??
    PREPARES[lane].map((stage) => ({ stage, at: 'todo' as StepAt }))
  const middle: WorkStep[] = []
  for (const step of server) {
    const label = named(step.stage)
    const last = middle[middle.length - 1]
    if (label) middle.push({ name: label[0], note: label[1], at: step.at })
    else if (last && BEHIND[step.at] > BEHIND[last.at]) last.at = step.at
  }
  const sentSomething = Boolean(w.file || w.shots.length)
  const out: WorkStep[] = []
  if (sentSomething || w.reused) {
    const bytes = w.file ? w.file.size : w.shots.reduce((n, f) => n + f.size, 0)
    out.push({
      name: sentSomething ? (w.phase === 'sending' ? 'Uploading' : 'Uploaded') : 'Already uploaded',
      note: w.file
        ? sizeOf(bytes)
        : w.shots.length
          ? `${w.shots.length} ${w.shots.length === 1 ? 'file' : 'files'} · ${sizeOf(bytes)}`
          : (w.reused ?? ''),
      at: sentSomething && w.phase === 'sending' ? 'now' : 'done',
    })
  }
  const started = out.length === 0 || out[0]!.at === 'done'
  //: Before the project exists, its first step starts once the upload is done.
  if (!w.preparation && started && middle[0]) middle[0].at = 'now'
  out.push(...middle)
  return out
}

/** How far along the rows are, 0 to 1 — the card's bar. A running row counts as half done. */
export function doneShare(steps: WorkStep[]): number {
  if (!steps.length) return 0
  const n = steps.reduce((sum, x) => sum + (x.at === 'done' ? 1 : x.at === 'now' ? 0.5 : 0), 0)
  return n / steps.length
}

/** `1.2 GB`, `340 MB`, `86 KB` — a size as someone reads it off their phone. */
export function sizeOf(n: number): string {
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)} GB`
  if (n >= 1024 ** 2) return `${Math.round(n / 1024 ** 2)} MB`
  return `${Math.max(1, Math.round(n / 1024))} KB`
}

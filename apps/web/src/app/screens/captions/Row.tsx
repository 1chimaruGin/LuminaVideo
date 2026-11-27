/**
 * One line in the list of lines: its words in each burnt-in language, its timing, and the
 * controls on it. A row redraws only when what it shows changes (`Row`'s comparison), which is
 * what keeps a list of a thousand lines editable.
 */
import { Fragment, memo, useEffect, useRef, useState } from 'react'
import { formatPosition } from '../../time'
import { findNameSource } from '../../../api/queries'
import type { Name } from '../../rows'
import { IconTrash } from '../../icons'
import { UNSPACED } from '../../cut'
import { type Cue, type Token, type WordPick, inside, lineIn, rushedAt } from './model'

/** The words of one line, each a target: click to select, drag or Shift-click for a run, and
 *  the preview jumps to where it is said. */
function SaidLine({
  words,
  onWord,
  onHear,
}: {
  words: Token[]
  onWord?: (id: string, how: WordPick) => void
  onHear?: (id: string) => void
}) {
  //: The drag follows the pointer over the whole list, not this line's words: a run can start
  //: in one line and end in the next. Mouse only — on a touch screen a drag scrolls the list.
  const drag = (from: string) => {
    let last = from
    const move = (ev: PointerEvent) => {
      const hit = document.elementFromPoint(ev.clientX, ev.clientY)
      const id = hit instanceof HTMLElement ? hit.closest<HTMLElement>('[data-word]')?.dataset.word : undefined
      if (id && id !== last) {
        last = id
        onWord?.(id, 'drag')
      }
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
  }
  //: A space between words, as the line is written — none in the scripts that use none, where
  //: a space would read as a pause. Without it a line had nowhere to wrap and ran off the edge.
  const gap = words.some((w) => UNSPACED.test(w.text)) ? '' : ' '
  return (
    <p className="ed2-said" data-guessed={words.some((w) => !w.timed) || undefined}>
      {words.map((w, i) => (
        <Fragment key={w.id}>
          {i ? gap : null}
          <span
            className="ed2-w"
            data-cut={w.cut || undefined}
            data-picked={w.picked || undefined}
            data-filler={w.filler || undefined}
            role={w.cut ? undefined : 'button'}
            tabIndex={w.cut ? undefined : -1}
            data-word={w.cut ? undefined : w.id}
            title={w.cut ? 'Cut from the video — Undo puts it back' : w.filler ? 'A filler — select it and press Delete' : undefined}
            onPointerDown={(e) => {
              if (w.cut || !onWord) return
              e.preventDefault()
              e.stopPropagation()
              const how = e.shiftKey ? 'range' : e.ctrlKey || e.metaKey ? 'toggle' : 'only'
              onWord(w.id, how)
              onHear?.(w.id)
              if (how === 'only' && e.pointerType === 'mouse' && e.button === 0) drag(w.id)
            }}
          >
            {w.text}
          </span>
        </Fragment>
      ))}
    </p>
  )
}

/** A line whose every word was cut: kept in its place, struck through, so it can be found. */
export function CutLine({ words }: { words: Token[] }) {
  return (
    <div className="ed-cue ed2-cutline">
      <span className="ed-n-col" />
      <div className="ed-cue-lines">
        <SaidLine words={words} />
        <small>Cut from the video</small>
      </div>
    </div>
  )
}

/** One cue: when it shows, what it says, and whether it can be read in the time given. */
export function Insert({ onAdd }: { onAdd: () => void }) {
  /*
   * "Put a line here."
   *
   * A thin strip between two cues rather than one button at the end of the list, because the
   * position is the whole request: a line the engine missed belongs at a particular moment,
   * and adding it at the end and dragging it into place is the same job done twice.
   *
   * Quiet until hovered. Forty of these down the side of a caption list would otherwise be
   * the loudest thing on the screen.
   */
  return (
    <button className="ed-insert" onClick={onAdd} title="Add a line here">
      <span>+ line</span>
    </button>
  )
}

/**
 * A row redraws only when what it shows changes — its line, its neighbours' bounds, whether it
 * is the line playing, a search hit. Its actions are not compared: they call through the
 * editor's `rowActs` ref, so the ones it already holds are never stale.
 */
export const Row = memo(RowView, (a, b) => {
  for (const key of Object.keys(b) as (keyof typeof b)[]) {
    if (typeof b[key] === 'function') continue
    if (key === 'tracks') {
      if (a.tracks.join('|') !== b.tracks.join('|')) return false
      continue
    }
    if (a[key] !== b[key]) return false
  }
  return true
})

function RowView({
  cue,
  index,
  spoken,
  tracks,
  reference,
  inEnglish,
  cps,
  burnt,
  onFlip,
  live,
  ceiling,
  floor,
  glossary,
  names,
  onSeek,
  onPeek,
  onText,
  onTime,
  onKeep,
  onName,
  onRemove,
  onInsert,
  picture = null,
  pictureIsClip = false,
  onPicture,
  match = false,
  said,
  saidHidden = false,
  onWord,
  onHear,
  unsaid = false,
}: {
  /** A dub's line its voice could not say to the end in its time (`voice_cut_lines`). */
  unsaid?: boolean
  /** Whether find-and-replace has a hit in this line. */
  /** Whether the search matches this line — and whether it is the match being looked at. */
  match?: boolean | 'current'
  cue: Cue
  index: number
  /** What was said, when that differs from what is written. `null` when not a translation. */
  spoken: string | null
  tracks: string[]
  /** Whether to show the source line underneath for checking. */
  reference: boolean
  /** Whether this line's source is shown in English rather than as it was spoken. */
  inEnglish: boolean
  /** Characters per second this language sustains, from the server — see `readableMs`. */
  cps: number
  /** The text that will actually be burnt in, which is what has to be readable. */
  burnt: string
  /** Switch this one line between as-spoken and English. */
  onFlip: () => void
  live: boolean
  ceiling: number
  floor: number
  glossary: string[]
  /** Names with a saved spelling, so one already saved is not offered again. */
  names: Name[]
  onSeek: () => void
  /** Put the preview at a moment, to show what a timing change did. */
  onPeek: (ms: number) => void
  onText: (text: string) => void
  /** `onFail` runs if the save is refused, so the row can drop the time it was showing. */
  onTime: (startMs: number, endMs: number, onFail: () => void) => void
  onKeep: (term: string) => void
  /** Always translate `term` into `code` as `spelled` — in this video and every later one. */
  onName: (term: string, code: string, spelled: string) => void
  /** Throw this line away. */
  onRemove: () => void
  /** Add a line in the gap after this one. */
  onInsert: () => void
  /** Narrate: the picture under this line, and how to choose another. Absent elsewhere. */
  picture?: string | null
  pictureIsClip?: boolean
  onPicture?: () => void
  /** What was said, word by word, where the video can be cut by it. Absent on a narration. */
  said?: Token[]
  /** "Show original" is off: `said` is not drawn, though the row is laid out as with it. */
  saidHidden?: boolean
  /** Select a word to cut — see `WordPick` for how a press changes the selection. */
  onWord?: (id: string, how: WordPick) => void
  /** Put the preview where this word is said. */
  onHear?: (id: string) => void
}) {
  const row = useRef<HTMLDivElement>(null)
  //: The words a creator sees on screen, when they are exactly what was said: one line, not
  //: the same sentence three times. The text box opens on a double-click or the pencil.
  const [editing, setEditing] = useState(false)
  const plain = (t: string) => t.replace(/\s+/g, ' ').trim()
  const sameAsSaid =
    !!said?.length &&
    tracks.length === 1 &&
    plain(lineIn(cue, tracks[0]!, spoken)) ===
      plain(said.filter((w) => !w.cut).map((w) => w.text).join(' '))
  const quiet = sameAsSaid && !editing
  const seekQueued = useRef(false)
  const seekSoon = () => {
    if (seekQueued.current) return
    seekQueued.current = true
    //: After the next paint, not merely after this task: the caret is drawn first.
    requestAnimationFrame(() =>
      window.setTimeout(() => {
        seekQueued.current = false
        onSeek()
      }, 0),
    )
  }
  /*
   * Whatever is selected inside this row's primary line.
   *
   * Selecting the word is how a creator notices the problem in the first place — they are
   * reading the line, they hit "Computer", and they think "not that one". Offering it right
   * there beats making them retype it into a panel.
   */
  const [picked, setPicked] = useState<{ text: string; code: string } | null>(null)
  /** The language this line was written in; every other track is a translation of it. */
  const original = spoken ?? tracks[0]
  /*
   * A translated name being saved: its spelling here, and the name as it is in the original.
   *
   * Selecting in a *translated* line means something different from selecting in the
   * original. There the creator has spotted a name — usually right after correcting how it
   * is spelled — and wants the next episode to spell it the same way. The translation alone
   * is not enough to save: it is matched against the original's text. So the name in the
   * original is looked up for them — they may not read the original at all — and can be
   * corrected by typing or by selecting it in the original line.
   */
  const [naming, setNaming] = useState<{
    code: string
    spelled: string
    term: string
    finding: boolean
  } | null>(null)
  const startNaming = (code: string, spelled: string) => {
    setNaming({ code, spelled, term: '', finding: true })
    void findNameSource(cue.sceneId, lineIn(cue, code, spoken), spelled).then((term) =>
      setNaming((n) =>
        n && n.spelled === spelled && n.code === code
          ? { ...n, term: n.term || term || '', finding: false }
          : n,
      ),
    )
  }
  /*
   * Only a name the original actually contains can be saved.
   *
   * Translation applies a name by finding it in the source line, so anything else would never
   * match — and the way that happened was the translation itself typed back in, saving
   * "ကျော်ကျော်" as the translation of "ကျော်ကျော်".
   */
  const nameUsable =
    !!naming &&
    !!naming.term.trim() &&
    naming.term.trim() !== naming.spelled &&
    cue.text.toLowerCase().includes(naming.term.trim().toLowerCase())
  const catchSelection = (code: string) => (e: React.SyntheticEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget
    const term = el.value.slice(el.selectionStart, el.selectionEnd).trim()
    const usable = term.length > 1 && term.length < 60
    if (naming && code === original) {
      if (usable) setNaming({ ...naming, term })
      return
    }
    setPicked(usable ? { text: term, code } : null)
  }
  const saveName = () => {
    if (!naming || !nameUsable) return
    onName(naming.term, naming.code, naming.spelled)
    setNaming(null)
  }
  /*
   * The timing as the creator has just set it.
   *
   * Held here until the saved cue catches up, so three quick clicks on + move the line three
   * tenths rather than one: each step builds on the last instead of on a value the server has
   * not echoed back yet.
   */
  const [pending, setPending] = useState<{ start: number; end: number } | null>(null)
  useEffect(() => {
    if (pending && pending.start === cue.startMs && pending.end === cue.endMs) setPending(null)
  }, [pending, cue.startMs, cue.endMs])
  const startMs = pending?.start ?? cue.startMs
  const endMs = pending?.end ?? cue.endMs
  const retime = (start: number, end: number, show: number) => {
    const asked = { start, end }
    setPending(asked)
    //: Refused: back to the saved timing — the toast says why — rather than showing, for
    //: good, a time the server never took. Only this attempt's, so a later one stands.
    onTime(start, end, () => setPending((now) => (now === asked ? null : now)))
    onPeek(show)
  }
  const shown = endMs - startMs

  /*
   * Comfortable reading time for this text, in this language.
   *
   * From the language pack's characters-per-second, which ranges from 7.5 for Chinese to 17
   * for English. A fixed threshold — what most tools use — is an English threshold, and it
   * tells a Chinese or Burmese creator that a caption they cannot possibly read is fine.
   */
  const rushed = burnt.trim().length > 0 && rushedAt(burnt, cps, shown)

  // Follow playback. Without this the list and the video drift apart the moment the track is
  // longer than the window, and the creator is hunting for the line they can hear.
  useEffect(() => {
    if (live) row.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [live])

  return (
    <>
      {/*
        * Selecting a line shows it. Clicking or tabbing anywhere into a row puts the preview on
        * the frames it is burnt into, so checking how a line looks is one click rather than a
        * scrub. Not when it is already the line on screen: editing it must not yank the video
        * back to its first frame on every keystroke-click.
        */}
      <div
        className="ed-cue"
        data-scene={cue.sceneId}
        data-live={live}
        data-rushed={rushed}
        data-unsaid={unsaid || undefined}
        data-match={match === 'current' ? 'current' : match || undefined}
        ref={row}
        //: After the click has put the caret down, and once for pointer and focus together: the
        //: preview catching up is not worth the field taking a moment to accept a key.
        onPointerDownCapture={() => {
          if (!live) seekSoon()
        }}
        onFocusCapture={() => {
          if (!live) seekSoon()
        }}
      >
        <div className="ed-n-col">
          {/* When it is said; a narration's lines are counted, since its pictures are. */}
          <button className="ed-n" onClick={onSeek} title="Jump the video here">
            {onPicture ? String(index + 1).padStart(2, '0') : formatPosition(cue.startMs)}
          </button>
          {/* The pace card's "too fast", on the line it means: the words panel hides the
              timing column, where only the length's colour said so. "Cut short" when it is on
              screen for less than any caption can be read: a cut or the video's end trims
              it, and fixing the pace cannot give it time. */}
          {rushed ? (
            <span
              className="ed-fast"
              title={
                shown < 700
                  ? 'Under a second on screen: a cut or the end of the video trims it. Move the cut, or delete the line.'
                  : 'Too fast to read comfortably in this language'
              }
            >
              {shown < 700 ? 'cut short' : 'too fast'}
            </span>
          ) : null}
          {unsaid ? (
            <span
              className="ed-unsaid"
              title="The voice is cut off before it finishes this line. Shorten the words, give the line more time, or raise the speed — then generate again."
            >
              voice cut
            </span>
          ) : null}
          {onPicture ? (
            <button
              className="ed-pic"
              onClick={onPicture}
              title="Choose the picture under this line"
              aria-label={`Picture for line ${index + 1}`}
            >
              {picture ? (
                pictureIsClip ? (
                  <video src={picture} muted preload="metadata" playsInline />
                ) : (
                  <img src={picture} alt="" loading="lazy" />
                )
              ) : null}
            </button>
          ) : null}
        </div>

        {/*
          * Throwing a line away.
          *
          * Needed as much as adding one: a speech engine writes lines over music that nobody
          * said, and until now there was no way to remove them from the editor at all.
          */}
        <button
          className="ed-drop"
          onClick={onRemove}
          title="Remove this line"
          aria-label="Remove this line"
        >
          {/* A bin, not a cross: beside the pencil, a cross read as "stop editing". */}
          <IconTrash size={14} />
        </button>

        <div className="ed-cue-lines">
          {said?.length ? (
            <div
              className="ed2-said-row"
              data-hidden={saidHidden || undefined}
              onDoubleClick={() => setEditing(true)}
            >
              {saidHidden ? null : <SaidLine words={said} onWord={onWord} onHear={onHear} />}
              {!editing ? (
                <button
                  type="button"
                  className="ed2-edit"
                  title="Change the words shown on screen"
                  aria-label={`Edit line ${index + 1}`}
                  onClick={() => setEditing(true)}
                >
                  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path d="M3 11.5V13h1.5l7-7-1.5-1.5-7 7zM11.5 3.5l1 1" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </button>
              ) : null}
            </div>
          ) : null}
          {/*
           * Under what was said, the words that burn in — read here, edited in the inspector
           * or by a double-click on them, which opens them in place.
           */}
          {quiet ? null : said?.length && !editing ? (
            tracks.map((code) => (
              <p key={code} className="ed2-tr" lang={code} onDoubleClick={() => setEditing(true)}>
                {lineIn(cue, code, spoken)}
              </p>
            ))
          ) : tracks.map((code, t) => (
            <CueText
              key={code}
              code={code}
              secondary={t > 0}
              text={lineIn(cue, code, spoken)}
              // Only the primary is editable: the others are translations of it, and letting
              // them drift apart silently is how a bilingual track stops being bilingual.
              onText={t === 0 ? onText : undefined}
              onSelect={catchSelection(code)}
              onBlur={() => setPicked(null)}
              label={`Line ${index + 1}${t > 0 ? ` in ${code}` : ''}`}
            />
          ))}
          {/*
           * What the caption is being checked against.
           *
           * Not a track — it is never burnt in — so it is a paragraph rather than another
           * textarea, and visibly not editable. Hidden when it would only repeat the caption.
           */}
          {reference && !said?.length ? (
            <p
              className="ed-cue-ref"
              lang={inEnglish ? 'en' : (cue.spokenLanguage ?? undefined)}
              // The original line, when the primary is a translation: where the name being
              // saved is selected from. Not while it is showing English instead.
              onMouseUp={() => {
                if (!naming || inEnglish) return
                const term = window.getSelection()?.toString().trim() ?? ''
                if (term.length > 1 && term.length < 60) setNaming({ ...naming, term })
              }}
            >
              {/*
               * The tag is the switch.
               *
               * It says which language this line is showing in, and pressing it swaps between
               * as-spoken and English. Per line because that is where the need is: most of a
               * track is already readable and only the odd line is in a script the creator
               * cannot read — a whole-file control would translate English into English for
               * everything else.
               */}
              {cue.spokenLanguage && cue.spokenLanguage !== 'en' ? (
                <button
                  type="button"
                  className="cue-lang"
                  onClick={onFlip}
                  aria-pressed={inEnglish}
                  title={inEnglish ? 'Show it as spoken' : 'Show it in English'}
                >
                  {inEnglish ? 'EN' : cue.spokenLanguage.toUpperCase()}
                </button>
              ) : null}
              {(inEnglish ? (cue.translations.en ?? '') : cue.text) || '…'}
            </p>
          ) : null}
          {picked &&
          picked.code === original &&
          !glossary.some((g) => g.toLowerCase() === picked.text.toLowerCase()) ? (
            <button
              className="ed-keep"
              // `onMouseDown`, not `onClick`: clicking blurs the textarea first, which clears
              // the selection and unmounts this button before the click ever lands.
              onMouseDown={(e) => {
                e.preventDefault()
                onKeep(picked.text)
                setPicked(null)
              }}
            >
              Keep &ldquo;{picked.text}&rdquo; untranslated
            </button>
          ) : null}
          {picked &&
          picked.code !== original &&
          !names.some((n) => n.as[picked.code] === picked.text) ? (
            <button
              className="ed-keep"
              onMouseDown={(e) => {
                e.preventDefault()
                startNaming(picked.code, picked.text)
                setPicked(null)
              }}
            >
              Always translate it as &ldquo;{picked.text}&rdquo;
            </button>
          ) : null}
          {naming ? (
            <div className="ed-name">
              <span>
                &ldquo;{naming.spelled}&rdquo; <small>{naming.code.toUpperCase()}</small> is the
                translation of
              </span>
              <input
                autoFocus
                value={naming.term}
                placeholder={
                  naming.finding ? 'Finding it in the original…' : 'Select it in the original line'
                }
                onChange={(e) => setNaming({ ...naming, term: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') saveName()
                  if (e.key === 'Escape') setNaming(null)
                }}
                aria-label="The name in the original line"
              />
              <button onClick={saveName} disabled={!nameUsable}>
                Save for every episode
              </button>
              <button onClick={() => setNaming(null)}>Cancel</button>
              {naming.term.trim() && !nameUsable ? (
                <em>Not in the original line — select the name there.</em>
              ) : null}
            </div>
          ) : null}
      </div>

      <div className="ed-cue-time">
        {/*
          * Each edge has its own − and +: a tenth of a second per click, a whole second with
          * Shift. After each step the preview goes to the edge that moved — the frame the line
          * now appears on, or the moment just before it goes — so the change is seen, not
          * imagined.
          */}
        <Nudge
          ms={startMs}
          min={floor}
          max={endMs - 200}
          label={`Line ${index + 1} starts`}
          onChange={(at) => retime(at, endMs, inside(at, endMs))}
        />
        <i className="ed-arrow">→</i>
        <Nudge
          ms={endMs}
          min={startMs + 200}
          max={ceiling}
          label={`Line ${index + 1} ends`}
          onChange={(at) => retime(startMs, at, Math.max(startMs, at - 400))}
        />
        <span
          className="ed-len"
          data-warn={rushed}
          title={rushed ? 'Too fast to read comfortably in this language' : undefined}
        >
          {(shown / 1000).toFixed(1)}s
        </span>
      </div>
      </div>
      {/* The gap after this line, offered as somewhere to put another. */}
      <Insert onAdd={onInsert} />
    </>
  )
}

/**
 * A line's start or end, typed, with − and + either side: a tenth of a second a press, a second
 * with Shift, kept between the lines around it. `onStep` is told where a step landed, so the
 * preview can go to the frame that changed.
 *
 * `ms` is the time as last asked for, not as last saved: the caller holds presses ahead of the
 * save, because a step on one edge has to carry the other edge as just set, which a field that
 * only knows its own edge cannot do.
 */
export function TimeStep({
  ms,
  min,
  max,
  label,
  onChange,
  onStep,
}: {
  ms: number
  min: number
  max: number
  label: string
  onChange: (ms: number) => void
  onStep: (ms: number) => void
}) {
  const step = (dir: 1 | -1) => (e: React.MouseEvent) => {
    const next = Math.round(Math.min(Math.max(ms + dir * (e.shiftKey ? 1000 : 100), min), max))
    if (next === ms) return
    onChange(next)
    onStep(next)
  }
  return (
    <span className="ed2-tc-step">
      <button
        type="button"
        aria-label={`${label} earlier`}
        title="0.1s earlier — Shift for a second"
        disabled={ms <= min}
        onClick={step(-1)}
      >
        −
      </button>
      <Timecode ms={ms} min={min} max={max} label={label} onChange={onChange} />
      <button
        type="button"
        aria-label={`${label} later`}
        title="0.1s later — Shift for a second"
        disabled={ms >= max}
        onClick={step(1)}
      >
        +
      </button>
    </span>
  )
}

/**
 * A timecode with a − and a + above it, for the adjustment that is nearly always a
 * tenth or two: a caption a beat early or late. Shift steps a whole second. Clamped exactly as
 * the timecode is, so a line can never be pushed into its neighbour.
 */
function Nudge({
  ms,
  min,
  max,
  label,
  onChange,
}: {
  ms: number
  min: number
  max: number
  label: string
  onChange: (ms: number) => void
}) {
  const step = (dir: 1 | -1) => (e: React.MouseEvent) => {
    const next = Math.min(Math.max(ms + dir * (e.shiftKey ? 1000 : 100), min), max)
    if (next !== ms) onChange(Math.round(next))
  }
  return (
    <span className="ed-nudge">
      {/* Above the field rather than beside it, so the row keeps its width for the words. */}
      <span className="ed-nudge-steps">
        <button
          type="button"
          onClick={step(-1)}
          disabled={ms <= min}
          aria-label={`${label}: 0.1 seconds earlier`}
          title="0.1s earlier · Shift: 1s"
        >
          −
        </button>
        <button
          type="button"
          onClick={step(1)}
          disabled={ms >= max}
          aria-label={`${label}: 0.1 seconds later`}
          title="0.1s later · Shift: 1s"
        >
          +
        </button>
      </span>
      <Timecode ms={ms} min={min} max={max} label={label} onChange={onChange} />
    </span>
  )
}

/**
 * A timecode you set the way you set a clock.
 *
 * Editable — but not a text box. A free text field asks for a whole formatted string, accepts
 * anything, and validates afterwards; `0:12.8` is three separate quantities and typing it
 * means retyping the two you did not want to change. This is what a native time input and
 * every editing suite's timecode field do instead: minutes, seconds and tenths as their own
 * segments, each one a spinner.
 *
 *   - **arrows** step the focused segment, which is the common edit — a caption is usually a
 *     tenth early, not at the wrong minute;
 *   - **digits** type into it and move on when it is full;
 *   - **left/right** walk between segments, so a whole timecode is enterable from the keyboard
 *     without ever selecting text.
 *
 * Every route clamps against the neighbouring cues, because burnt-in captions cannot overlap.
 */
function Timecode({
  ms,
  min,
  max,
  label,
  onChange,
}: {
  ms: number
  min: number
  max: number
  label: string
  onChange: (ms: number) => void
}) {
  const [typing, setTyping] = useState<{ part: number; digits: string } | null>(null)
  const field = useRef<HTMLSpanElement>(null)

  const total = Math.max(0, ms) / 1000
  const parts = [
    Math.floor(total / 60),
    Math.floor(total % 60),
    Math.floor((total * 10) % 10),
  ]
  //: What each segment is worth, and how far it counts before wrapping.
  const SEGMENTS = [
    { ms: 60_000, cap: 100, pad: 1, name: 'minutes' },
    { ms: 1_000, cap: 60, pad: 2, name: 'seconds' },
    { ms: 100, cap: 10, pad: 1, name: 'tenths' },
  ]

  const clamp = (v: number) => Math.min(Math.max(v, min), max)

  const bump = (part: number, by: number) => {
    const next = clamp(ms + by * SEGMENTS[part]!.ms)
    if (Math.round(next) !== ms) onChange(next)
  }

  const set = (part: number, value: number) => {
    const rest = ms - parts[part]! * SEGMENTS[part]!.ms
    const next = clamp(rest + value * SEGMENTS[part]!.ms)
    if (Math.round(next) !== ms) onChange(next)
  }

  const focusPart = (el: HTMLElement | null, part: number) => {
    const box = el?.closest('.ed-clockfield')
    const seg = box?.querySelectorAll<HTMLElement>('[data-part]')[part]
    seg?.focus()
  }

  const onKey = (e: React.KeyboardEvent<HTMLSpanElement>, part: number) => {
    const seg = SEGMENTS[part]!
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault()
      setTyping(null)
      bump(part, e.key === 'ArrowUp' ? 1 : -1)
    } else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault()
      setTyping(null)
      focusPart(e.currentTarget, Math.min(2, Math.max(0, part + (e.key === 'ArrowRight' ? 1 : -1))))
    } else if (/^[0-9]$/.test(e.key)) {
      e.preventDefault()
      // Digits accumulate within the segment, then hand over — 1, 2 in the seconds segment
      // means twelve seconds, not one then two.
      const digits = ((typing?.part === part ? typing.digits : '') + e.key).slice(-seg.pad)
      const value = Number(digits)
      setTyping({ part, digits })
      set(part, Math.min(value, seg.cap - 1))
      if (digits.length >= seg.pad) {
        setTyping(null)
        if (part < 2) focusPart(e.currentTarget, part + 1)
      }
    } else if (e.key === 'Backspace' || e.key === 'Delete') {
      e.preventDefault()
      setTyping(null)
      set(part, 0)
    }
  }

  /*
   * Wheel over the focused segment steps it, like every other spinner.
   *
   * Registered by hand rather than with `onWheel`, because React attaches wheel listeners
   * passively: `preventDefault` there does nothing but log a warning, and the list scrolls
   * away underneath while the value changes. Focus is required first, or scrolling past the
   * list would silently retime whatever cue happened to be under the pointer.
   */
  useEffect(() => {
    const el = field.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      const seg = (e.target as HTMLElement | null)?.closest<HTMLElement>('[data-part]')
      if (!seg || document.activeElement !== seg) return
      e.preventDefault()
      bump(Number(seg.dataset.part), e.deltaY < 0 ? 1 : -1)
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  })

  return (
    <span className="ed-clockfield" ref={field} role="group" aria-label={label}>
      {SEGMENTS.map((seg, part) => (
        <span key={seg.name} style={{ display: 'contents' }}>
          {part > 0 ? <i aria-hidden="true">{part === 1 ? ':' : '.'}</i> : null}
          <span
            data-part={part}
            className="ed-seg"
            role="spinbutton"
            tabIndex={0}
            aria-label={`${label} ${seg.name}`}
            aria-valuenow={parts[part]}
            aria-valuemin={0}
            aria-valuemax={seg.cap - 1}
            onKeyDown={(e) => onKey(e, part)}
            onBlur={() => setTyping(null)}
          >
            {String(parts[part]).padStart(seg.pad, '0')}
            {/* Says it is a spinner, on the segment the arrows are actually moving. */}
            <u aria-hidden="true" />
          </span>
        </span>
      ))}
    </span>
  )
}

/**
 * One editable caption line.
 *
 * Its own component because of the caret.
 *
 * The textarea used to be driven straight from server state: every keystroke fired a mutation,
 * the mutation invalidated the plan, the plan came back, and the `value` prop was replaced
 * mid-word — which makes React re-set the element's value and drop the caret at the end. You
 * type three characters into the middle of a line and the next one lands at the end of it.
 *
 * It is worst in Burmese and Thai, and not because of the fix — because those scripts have no
 * word spaces, so editing *is* placing the caret inside a cluster, every time.
 *
 * So the field owns its text while it has focus, and accepts the server's version only when it
 * does not. The edit still saves on every keystroke; what stops is the round trip reaching back
 * in and moving the cursor.
 */
export function CueText({
  code,
  text,
  secondary,
  label,
  onText,
  onSelect,
  onBlur,
}: {
  code: string
  text: string
  secondary: boolean
  label: string
  onText?: (text: string) => void
  onSelect?: (e: React.SyntheticEvent<HTMLTextAreaElement>) => void
  onBlur?: () => void
}) {
  const [draft, setDraft] = useState(text)
  const focused = useRef(false)
  /*
   * Saved when the typing pauses, not on every key.
   *
   * The field shows its own draft while it has focus, so a key appears at once; telling the
   * editor on every one redrew the whole screen per keystroke — a sixth of a second each, and
   * typing a word fell visibly behind the hands. Leaving the field saves what is pending.
   */
  const pending = useRef<string | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const send = useRef(onText)
  send.current = onText
  const flush = () => {
    window.clearTimeout(timer.current)
    if (pending.current !== null) {
      send.current?.(pending.current)
      pending.current = null
    }
  }
  useEffect(() => () => flush(), [])

  //: Someone else's change — a re-transcription, a translation, the pace fix rewriting a line
  //: — still lands, as long as this field is not the one being typed into.
  useEffect(() => {
    if (!focused.current) setDraft(text)
  }, [text])

  return (
    <textarea
      rows={1}
      lang={code}
      data-sub={secondary}
      value={focused.current ? draft : text}
      readOnly={secondary}
      onFocus={() => {
        focused.current = true
        setDraft(text)
      }}
      onChange={
        onText
          ? (e) => {
              setDraft(e.target.value)
              pending.current = e.target.value
              window.clearTimeout(timer.current)
              timer.current = window.setTimeout(flush, 300)
            }
          : undefined
      }
      onSelect={onSelect}
      onBlur={() => {
        flush()
        focused.current = false
        onBlur?.()
      }}
      aria-label={label}
    />
  )
}


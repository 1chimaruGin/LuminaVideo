/**
 * The words column's own parts: its heading, and the clean-up and pace cards folded over the
 * lines. The lines themselves are `Row`s, which the screen lays out, since each is wired into
 * its handlers.
 *
 * The clean-up and the pace sit over the lines because lines too fast to read are a fault in
 * the words — in the inspector's caption settings they were a tab away from them. The pace is
 * in every lane — a recap's captions have to be read as much as any — the clean-up only where
 * the footage's own speech stays.
 */
import type { DeadAirGap } from '../../cut'
import { IconChevron, IconClock, IconClose, IconSpark } from '../../icons'
import { formatPosition } from '../../time'
import { type Cue, burntIn } from './model'

/**
 * The column's heading: what it is, then the same tools on every lane — the length (as it was
 * → as it is, once cut), find and replace, and put away.
 */
export function WordsHead({
  title,
  intro,
  fullMs,
  duration,
  finding,
  onFind,
  onHide,
}: {
  title: string
  /** A recap's or a narration's: a bigger heading, and what to do here. */
  intro: string | null
  /** The upload's whole length, and the finished video's. */
  fullMs: number
  duration: number
  finding: boolean
  onFind: () => void
  onHide: () => void
}) {
  return (
    <header className="ed2-head">
      {intro ? (
        <div className="ed2-head-big">
          <h2>{title}</h2>
          <p>{intro}</p>
        </div>
      ) : (
        <b>{title}</b>
      )}
      <span className="ed2-head-end">
        <small>
          {fullMs && Math.abs(fullMs - duration) > 400
            ? `${formatPosition(fullMs)} → ${formatPosition(duration)}`
            : formatPosition(duration)}
        </small>
        <button
          type="button"
          className="ed2-icon sm"
          aria-pressed={finding}
          onClick={onFind}
          title="Find and replace"
          aria-label="Find and replace"
        >
          <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <circle cx="7" cy="7" r="5" stroke="currentColor" strokeWidth="1.5" />
            <path d="M11 11l3.5 3.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
        </button>
        <button type="button" className="ed2-icon sm ed2-close" aria-label="Hide the words" title="Hide the words" onClick={onHide}>
          <IconClose size={14} />
        </button>
      </span>
    </header>
  )
}

/** The row of toggles over the lines, each opening its card under the row. */
export function WordsPeeks({
  clean,
  pace,
}: {
  /** The clean-up's: how many it would take out, of how many found, and how long they play. */
  clean: { count: number; found: number; kept: number; ms: number; open: boolean; onToggle: () => void } | null
  /** The pace's: how many lines are too fast. */
  pace: { tooFast: number; open: boolean; onToggle: () => void } | null
}) {
  if (!clean && !pace) return null
  return (
    <div className="ed2-peeks">
      {clean ? (
        <button type="button" className="ed2-clean-peek" aria-expanded={clean.open} onClick={clean.onToggle}>
          <IconSpark size={13} />
          Clean up · {clean.count}
          {clean.kept ? ` of ${clean.found}` : ''} · {(clean.ms / 1000).toFixed(1)} s
          <IconChevron size={12} />
        </button>
      ) : null}
      {pace ? (
        <button type="button" className="ed2-clean-peek" aria-expanded={pace.open} onClick={pace.onToggle}>
          <IconClock size={13} />
          {pace.tooFast ? `Pace · ${pace.tooFast} too fast` : 'Pace fixed'}
          <IconChevron size={12} />
        </button>
      ) : null}
    </div>
  )
}

/**
 * The clean-up: the fillers and long pauses still playing, as times to jump to — as the pace
 * card lists its lines — each with a tick: ticked is cut by Remove, unticked is kept.
 */
export function CleanupCard({
  fillers,
  pauses,
  ms,
  kept,
  marks,
  canRemove,
  onToggle,
  onRemove,
  onSeek,
  recap = false,
  gap,
  onGap,
}: {
  /** A recap's: the silences are where its voice stops, so they are named that. */
  recap?: boolean
  /** A recap's: the shortest silence cut and the breath kept each side, set by two sliders. */
  gap?: DeadAirGap
  onGap?: (next: DeadAirGap) => void
  /** How many of each Remove would take out, and how long they play. */
  fillers: number
  pauses: number
  ms: number
  /** Whether Remove has anything to take out. */
  canRemove: boolean
  /** Which the creator unticked, by `marks` key. */
  kept: ReadonlySet<string>
  marks: { key: string; ms: number; what: string }[]
  onToggle: (key: string) => void
  onRemove: () => void
  onSeek: (ms: number) => void
}) {
  return (
    <div className="ed2-clean">
      <IconSpark size={15} />
      <span>
        {!fillers && !pauses
          ? 'All kept'
          : fillers && pauses
            ? `${fillers + pauses} fillers and pauses`
            : fillers
              ? `${fillers} ${fillers === 1 ? 'filler' : 'fillers'}`
              : recap
                ? `${pauses} ${pauses === 1 ? 'silence' : 'silences'}`
                : `${pauses} long ${pauses === 1 ? 'pause' : 'pauses'}`}
        {fillers || pauses ? ` · ${(ms / 1000).toFixed(1)} s` : ''}
        {kept.size ? ` · ${kept.size} kept` : ''}
        <small>
          {recap
            ? 'Cuts the picture where the voice is silent, keeping a breath each side. Untick one to keep it.'
            : 'Cuts “um”s and silences over a second from the video. Untick one to keep it.'}
        </small>
      </span>
      <button type="button" className="btn sm ai" onClick={onRemove} disabled={!canRemove}>
        Remove
      </button>
      {recap && gap && onGap ? (
        <div className="ed2-clean-tune">
          <label title="Silences shorter than this are a narrator's beat, and stay">
            <small>Silences over</small>
            <input
              type="range"
              min={500}
              max={5000}
              step={100}
              value={gap.longerThanMs}
              onChange={(e) => onGap({ ...gap, longerThanMs: Number(e.target.value) })}
            />
            <b>{(gap.longerThanMs / 1000).toFixed(1)} s</b>
          </label>
          <label title="How much silence stays after a line ends, and again before the next starts">
            <small>Breath each side</small>
            <input
              type="range"
              min={0}
              max={500}
              step={50}
              value={gap.keepMs}
              onChange={(e) => onGap({ ...gap, keepMs: Number(e.target.value) })}
            />
            <b>{(gap.keepMs / 1000).toFixed(2)} s</b>
          </label>
        </div>
      ) : null}
      <div className="ed2-pace-lines ed2-clean-lines" role="list" aria-label={recap ? 'Silences' : 'Fillers and pauses'}>
        {marks.map((m) => {
          const keep = kept.has(m.key)
          return (
            <span key={m.key} role="listitem" className="chip ed2-pace-chip ed2-clean-chip" data-kept={keep || undefined}>
              <input
                type="checkbox"
                checked={!keep}
                onChange={() => onToggle(m.key)}
                aria-label={`${keep ? 'Cut' : 'Keep'} ${m.what} at ${formatPosition(m.ms)}`}
                title={keep ? 'Kept — tick to cut it with the rest' : 'Untick to keep this one'}
              />
              <button type="button" title={`Go to ${m.what}`} onClick={() => onSeek(m.ms)}>
                {formatPosition(m.ms)}
                <small>{m.what}</small>
              </button>
            </span>
          )
        })}
      </div>
    </div>
  )
}

/**
 * The pace: which lines go by faster than they can be read in this language, as times to jump
 * to — a count alone gave nothing to act on, and after a fix it read as the button having done
 * nothing — and the fixes: widen and reword, widen only, or put it all back.
 */
export function PaceCard({
  tooFast,
  cutShort,
  cues,
  track,
  language,
  fixed,
  fixing,
  resetting,
  canReset,
  onFix,
  onReset,
  onSeek,
}: {
  tooFast: ReadonlySet<string>
  /** How many of them are short because a cut or the video's end trims them, not their words. */
  cutShort: number
  cues: readonly Cue[]
  /** The language burnt in first, for each line's words in its tooltip. */
  track: string | undefined
  /** The language's English name: a native script mid-sentence, at this size, drew over the
   *  words beside it. */
  language: string
  /** The last fix has come back. */
  fixed: boolean
  /** Which fix is running — with its rewording, or timing only — if one is. */
  fixing: 'reword' | 'timing' | null
  resetting: boolean
  canReset: boolean
  onFix: (reword: boolean) => void
  onReset: () => void
  onSeek: (ms: number) => void
}) {
  const n = tooFast.size
  const busy = fixing !== null || resetting
  return (
    <section className="ed2-card ed2-pace" aria-label="Pace">
      <header>
        <b>Pace</b>
        {n ? <span className="ed2-badge">{n} too fast</span> : <small>Pace fixed</small>}
      </header>
      {n ? (
        <p className="ed2-card-p">
          {n} {n === 1 ? 'line goes' : 'lines go'} by faster than people can read {n === 1 ? 'it' : 'them'} in {language}.
        </p>
      ) : null}
      {n ? (
        <div className="ed2-pace-lines" role="list" aria-label="Lines too fast">
          {cues
            .filter((c) => tooFast.has(c.id))
            .map((c) => (
              <button
                key={c.id}
                type="button"
                role="listitem"
                className="chip ed2-pace-chip"
                title={burntIn(c, track)}
                onClick={() => onSeek(c.startMs)}
              >
                {formatPosition(c.startMs)}
                {/* On screen for less than any caption can be read: the cut or the end of the
                    video is what makes it short, not the words. */}
                {c.endMs - c.startMs < 700 ? <small>cut short</small> : null}
              </button>
            ))}
        </div>
      ) : null}
      {n && cutShort < n && fixed && !busy ? (
        <small className="ed2-card-note">
          Fixed what could be. {n === 1 ? 'This line has' : 'These have'} no pause around {n === 1 ? 'it' : 'them'} to
          borrow and {n === 1 ? 'is' : 'are'} as short as the words allow — shorten the words by hand, or move the cut
          next to {n === 1 ? 'it' : 'them'}.
        </small>
      ) : null}
      {n && cutShort === n ? (
        <small className="ed2-card-note">
          {n === 1 ? 'It is' : 'They are'} on screen for under a second because a cut, or the end of the video, trims{' '}
          {n === 1 ? 'it' : 'them'}. Move the cut, or delete the line.
        </small>
      ) : null}
      {n && cutShort < n ? (
        <>
          <button
            type="button"
            className="btn sm ai"
            disabled={busy}
            title="Widen each caption into the silence around it, and shorten the ones still too long"
            onClick={() => onFix(true)}
          >
            {fixing === 'reword' ? 'Fixing…' : 'Fix the pace'}
          </button>
          {/* The same widening without the rewrite, for a creator who would rather keep their
              wording and accept the pace. */}
          <button
            type="button"
            className="btn sm"
            disabled={busy}
            title="Widen each caption into the silence around it, without changing any words"
            onClick={() => onFix(false)}
          >
            {fixing === 'timing' ? 'Fixing…' : 'Timing only — keep my words'}
          </button>
        </>
      ) : null}
      {canReset ? (
        <button
          type="button"
          className="btn sm quiet"
          disabled={busy}
          title="Put back the timings and words as they were before the pace was fixed. Lines you changed by hand since stay as they are."
          onClick={onReset}
        >
          {resetting ? 'Resetting…' : 'Reset pace'}
        </button>
      ) : null}
      <small className="ed2-card-note">
        Fixing shortens wording and moves lines apart — and so does making a voice, with “Shorten lines too long to
        say” on. Reset pace puts the words back.
      </small>
    </section>
  )
}

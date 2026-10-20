/**
 * Script Studio — step 3.
 *
 * The highest-leverage screen in the product. The script decides scene count, voice length,
 * caption density and therefore cost, so this is the cheapest place to fix a video — a pacing
 * problem caught here costs a cent, and the same problem caught on the storyboard costs a
 * full round of generation.
 *
 * Three things make it more than a text box:
 *   - it is edited as beats, because every downstream stage needs the parts, not the prose;
 *   - length is measured in seconds as you type, from the language pack's reading speed, so
 *     "too long" is visible before anything is generated at the wrong pace;
 *   - the hook gets its own treatment, because 71% of viewers decide inside three seconds.
 *
 * One beat is "open" at a time — the one being written — and only it carries the rewrite
 * chips. Five chips under every line turned the script into a toolbar with words in it; the
 * lines are what is being read here, so the tools appear where the writing is.
 */
import { useEffect, useMemo, useState, type FormEvent } from 'react'

import { messageOf } from '../../api/errors'
import { useAskScript, useHooks, useQuote, useRewrite, useTiming } from '../../api/queries'
import { BEAT_SPEC, speakMs, type Beat, type BeatKind } from '../data'
import type { Studio } from '../live'
import { HeaderAction, View } from '../Shell'
import { LoadError } from '../Trouble'
import { IconPlus, IconSpark, IconTrash } from '../icons'

const TARGET_MS = 60_000

/** `3.5 s`: seconds to one place, spaced from the unit as the boards write it. */
const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`

/** The rewrite operations, and what each does. Keys match the API's `operation` values. */
const REWRITE_LABELS: [string, string][] = [
  ['tighter', 'Tighter'],
  ['simpler', 'Simpler'],
  ['punchier', 'Punchier'],
  ['concrete', 'More concrete'],
  ['shorter', 'Shorter'],
]

/**
 * The script as the writer handed it back, laid over the beats it replaces.
 *
 * Position for position, so a beat that is still there keeps the scene it is the line of —
 * "Make the storyboard" saves each line onto its own scene. A beat the change added has no
 * scene yet, exactly as one added with "+ Beat"; one it dropped leaves its scene untouched.
 */
function asBeats(before: Beat[], after: { kind: string; text: string }[]): Beat[] {
  const stamp = Date.now()
  return after.map((b, i) => ({
    ...(before[i]?.sceneId ? { sceneId: before[i].sceneId } : {}),
    id: before[i]?.id ?? stamp + i,
    kind: b.kind in BEAT_SPEC ? (b.kind as BeatKind) : 'turn',
    text: b.text,
  }))
}

export function Script({ s }: { s: Studio }) {
  const [hooksOpen, setHooksOpen] = useState(false)
  // The beat being written. The hook to begin with: it is the line most worth working on.
  const [open, setOpen] = useState<number | null>(null)
  const hooks = useHooks()
  const rewrite = useRewrite()
  const asking = useAskScript()
  const [instruction, setInstruction] = useState('')
  // The last change made from the ask bar: what the writer said it did, and the beats from
  // before it, so one press puts them back.
  const [asked, setAsked] = useState<{ said: string; before: Beat[] } | null>(null)

  const script = useMemo(() => s.beats.map((b) => b.text).join(' '), [s.beats])
  const active = open ?? s.beats[0]?.id ?? null

  /**
   * Length from the server's language pack, with the local estimate as the fallback.
   *
   * Both use the same characters-per-second figure, so they agree — but the pack is the one
   * that gets a new language without a frontend release, and reading speed varies about
   * threefold across scripts. The local copy exists so the number does not flicker between
   * keystrokes while the request is in flight.
   */
  const timing = useTiming(script, s.language, TARGET_MS)
  const local = s.beats.reduce((n, b) => n + speakMs(b.text, s.language), 0)
  const total = timing.data?.spoken_ms ?? local
  const over = total > TARGET_MS
  // What "Make the storyboard" will still cost. The draft starts by itself once the plan
  // exists, so by the time the script is here it is usually paid for and this is nothing —
  // and then the button names no price rather than one already spent.
  const quote = useQuote(s.projectId)
  const toPay = quote.data?.credits ?? 0
  const reading = useReadAloud(s.beats, s.language)

  const applyHook = (text: string) => {
    const hook = s.beats.find((b) => b.kind === 'hook')
    if (hook) s.setBeat(hook.id, text)
    setHooksOpen(false)
  }

  const ask = (e: FormEvent) => {
    e.preventDefault()
    const wanted = instruction.trim()
    if (!wanted || asking.isPending || !s.beats.length) return
    const before = s.beats
    asking.mutate(
      {
        beats: before.map(({ kind, text }) => ({ kind, text })),
        instruction: wanted,
        language: s.language,
        target_ms: TARGET_MS,
      },
      {
        onSuccess: (out) => {
          // An empty answer is not a script; keep the one there is rather than wipe it.
          if (!out.beats.length) return
          s.setBeats(asBeats(before, out.beats))
          setAsked({ said: out.said || 'Done.', before })
          setInstruction('')
          setOpen(null)
        },
      },
    )
  }

  const undoAsk = () => {
    if (!asked) return
    s.setBeats(asked.before)
    setAsked(null)
  }

  const openHooks = () => {
    setHooksOpen((open) => {
      if (!open && !hooks.data) hooks.mutate({ text: script, language: s.language })
      return !open
    })
  }

  return (
    <View>
      <HeaderAction>
        <button
          className="btn primary sm"
          onClick={() => {
            // Save before moving on. The storyboard generates from these lines, so an
            // unsaved edit would be silently generated around.
            s.saveBeats()
            s.go('board')
          }}
        >
          {toPay ? `Make the storyboard · ${toPay}` : 'Make the storyboard'}
        </button>
      </HeaderAction>

      <div className="gx-script">
        <div className="gx-script-head">
          <div>
            <h1 className="gx-h1">Say it out loud</h1>
            <p className="gx-lede">
              The cheapest place to fix anything. Every picture and every second of voice follows
              from these lines.
            </p>
          </div>
          {/* The browser's own voice, not the video's: enough to hear where a line drags,
              which is the point of reading it out loud, and it costs nothing. */}
          <button
            type="button"
            className="btn ai sm"
            onClick={reading.toggle}
            disabled={!reading.can || !s.beats.length}
            title={reading.can ? undefined : 'This browser cannot read text aloud'}
            aria-pressed={reading.on}
          >
            {reading.on ? 'Stop reading' : 'Read it to me'}
          </button>
        </div>

        <div className={`card gx-budget${over ? ' over' : ''}`}>
          <div className="gx-budget-top">
            <span>
              <b className="gx-num">{secs(total)}</b> of a {secs(TARGET_MS).replace('.0', '')}{' '}
              target
            </span>
            <span className="gx-quiet">
              {over
                ? `${secs(total - TARGET_MS)} over · trim a turn, or shorten the setup`
                : `${s.beats.length} beat${s.beats.length === 1 ? '' : 's'} · reads at a natural pace`}
            </span>
          </div>
          {/* The bar fills to the target, marked at its end. */}
          <div className="gx-budget-track" aria-hidden="true">
            <span className="gx-meter">
              <i style={{ width: `${Math.min(100, (total / TARGET_MS) * 100)}%` }} />
            </span>
            <b />
          </div>
        </div>

        <div className="gx-beats">
          {s.beats.map((b, i) => (
            <BeatRow
              key={b.id}
              n={i + 1}
              beat={b}
              lang={s.language}
              open={b.id === active}
              onOpen={() => setOpen(b.id)}
              onChange={(t) => {
                // Edited by hand since: "Undo" would now throw that edit away too.
                setAsked(null)
                s.setBeat(b.id, t)
              }}
              onAdd={() => s.addBeat(b.id)}
              onRemove={s.beats.length > 2 ? () => s.removeBeat(b.id) : undefined}
              onHooks={b.kind === 'hook' ? openHooks : undefined}
              hooksOpen={hooksOpen}
              onRewrite={(operation) =>
                rewrite.mutate(
                  { line: b.text, operation, language: s.language },
                  { onSuccess: (out) => s.setBeat(b.id, out.line) },
                )
              }
              busy={rewrite.isPending}
              // Which chip is working, so the one pressed says so rather than all five.
              pending={
                rewrite.isPending && rewrite.variables?.line === b.text
                  ? rewrite.variables.operation
                  : null
              }
            />
          ))}
          {!s.beats.length ? (
            <p className="gx-quiet">No script yet — this fills in once there is a plan.</p>
          ) : null}
        </div>

        {hooksOpen ? (
          <section className="gx-hooks">
            <div className="label">
              {hooks.isPending
                ? 'Writing some openings…'
                : hooks.isError
                  ? 'Other hooks'
                  : 'Other hooks — pick one'}
            </div>
            {/* Why there is nothing to pick, and a way to ask again — not a heading over an
                empty list. */}
            {hooks.isError ? (
              <LoadError
                error={hooks.error}
                onRetry={() => hooks.mutateAsync({ text: script, language: s.language })}
                what="Could not write other openings right now."
              />
            ) : null}
            <div className="hooks">
              {(hooks.data?.hooks ?? []).map((h) => (
                <button key={h.text} className="hookopt" onClick={() => applyHook(h.text)}>
                  {/* The pattern is named, not decorative: a creator who knows they picked
                      "surprising number" can write the next one themselves. */}
                  <em title={h.why}>{h.pattern}</em>
                  <span>{h.text}</span>
                </button>
              ))}
            </div>
          </section>
        ) : null}

        {/* A change to the whole script in the creator's own words — "make the hook funnier",
            "cut it to 15 seconds". Free; the answer replaces the beats and can be undone. */}
        <form className="gx-ask" onSubmit={ask} aria-busy={asking.isPending}>
          <IconSpark size={16} />
          <input
            aria-label="Ask for a change"
            placeholder="Ask for a change — “make the hook funnier”, “cut it to 15 seconds”"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            disabled={asking.isPending || !s.beats.length}
          />
          <button
            type="submit"
            className="btn primary sm"
            disabled={!instruction.trim() || asking.isPending || !s.beats.length}
          >
            {asking.isPending ? 'Changing…' : 'Change'}
          </button>
        </form>
        {/* Why it did not work, in the server's words — most often that the writing model is
            not configured here, which is a sentence and not a fault to retry. */}
        {asking.isError ? (
          <p className="gx-ask-note bad" role="status">
            {messageOf(asking.error, 'That change could not be made. Try again.')}
          </p>
        ) : asked ? (
          <p className="gx-ask-note" role="status">
            <span>{asked.said}</span>
            <button type="button" className="btn sm quiet" onClick={undoAsk}>
              Undo
            </button>
          </p>
        ) : null}
      </div>
    </View>
  )
}

function BeatRow({
  n,
  beat,
  lang,
  open,
  onOpen,
  onChange,
  onAdd,
  onRemove,
  onHooks,
  hooksOpen,
  onRewrite,
  busy,
  pending,
}: {
  n: number
  beat: Beat
  lang: string
  open: boolean
  onOpen: () => void
  onChange: (text: string) => void
  onAdd: () => void
  onRemove?: () => void
  onHooks?: () => void
  hooksOpen: boolean
  onRewrite: (operation: string) => void
  busy: boolean
  pending: string | null
}) {
  const spec = BEAT_SPEC[beat.kind]
  const ms = speakMs(beat.text, lang)
  const over = ms > spec.targetMs * 1.35

  return (
    <div className={`gx-beat ${beat.kind}${open ? ' on' : ''}`} onFocusCapture={onOpen}>
      <div className="gx-beat-kind">
        <b>{spec.label}</b>
        <span className={`gx-num${over ? ' over' : ''}`}>{secs(ms)}</span>
      </div>
      <div className="gx-beat-body">
        <textarea
          rows={2}
          value={beat.text}
          placeholder={spec.note}
          aria-label={`${spec.label}, beat ${n}`}
          onChange={(e) => onChange(e.target.value)}
        />
        {over ? <p className="gx-beat-over">{spec.note}</p> : null}
        {open ? (
          <div className="gx-beat-tools">
            {onHooks ? (
              <button type="button" className="chip" aria-pressed={hooksOpen} onClick={onHooks}>
                Other hooks
              </button>
            ) : null}
            {/* One operation, one beat. Never "regenerate everything" — the same principle
                as per-scene regeneration on the storyboard. */}
            {REWRITE_LABELS.map(([op, label]) => (
              <button
                key={op}
                type="button"
                className="chip"
                disabled={busy}
                onClick={() => onRewrite(op)}
              >
                {pending === op ? 'Rewriting…' : label}
              </button>
            ))}
            <span className="gx-grow" />
            <button
              type="button"
              className="chip"
              onClick={onAdd}
              title="Add a beat after this one"
            >
              <IconPlus size={13} /> Beat
            </button>
            {onRemove ? (
              <button
                type="button"
                className="chip gx-warn"
                onClick={onRemove}
                aria-label="Remove this beat"
                title="Remove this beat"
              >
                <IconTrash size={13} />
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
      <span className="gx-beat-n gx-num">{String(n).padStart(2, '0')}</span>
    </div>
  )
}

/**
 * The script read aloud by the browser, one beat after another.
 *
 * Its own voice, not the one the video will have — that is chosen later and costs money to
 * make. What this is for is free: hearing where a line runs long or trips, which reading it
 * silently hides. Stops when the screen goes, so it never talks over the next one.
 */
function useReadAloud(beats: Beat[], language: string) {
  const can = typeof window !== 'undefined' && 'speechSynthesis' in window
  const [on, setOn] = useState(false)

  useEffect(() => {
    if (!can) return
    return () => window.speechSynthesis.cancel()
  }, [can])

  const toggle = () => {
    if (!can) return
    const synth = window.speechSynthesis
    synth.cancel()
    if (on) {
      setOn(false)
      return
    }
    const lines = beats.map((b) => b.text.trim()).filter(Boolean)
    if (!lines.length) return
    lines.forEach((text, i) => {
      const say = new SpeechSynthesisUtterance(text)
      say.lang = language
      if (i === lines.length - 1) say.onend = () => setOn(false)
      synth.speak(say)
    })
    setOn(true)
  }

  return { can, on, toggle }
}

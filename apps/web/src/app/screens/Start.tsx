/**
 * Start — step 1.
 *
 * Six tasks. Pick one. That is the entire decision on this screen.
 *
 * It carried a text box as well, and that was the confusion: a screen that asks a question
 * *and* offers the answers has two entry points and no stated relationship between them. The
 * box could not be written properly either, because it did not yet know which task it was
 * collecting for — with Subtitle chosen it still said "Paste a link, write an idea".
 *
 * So the input lives on the next screen, where the task is known and the question can be the
 * right one. The two screens are drawn as one, though: the same list of tasks on the left, and
 * on the right what the chosen one needs. Here nothing is chosen yet, so the right-hand card
 * describes whichever task the pointer or the keyboard is on — what goes in and what comes out —
 * which is the question a creator is asking while their eye runs down the list.
 */
import { useState } from 'react'

import { GENERATE_PAUSED, RECIPES } from '../data'
import type { Studio } from '../live'
import { RECIPE_ART } from '../RecipeArt'
import { View } from '../Shell'

/**
 * The tasks as this screen and Home name them, in the order the design lists them.
 *
 * Shorter than `RECIPES` — "Clip", not "Clip video" — because these are labels on a list a
 * creator scans, and the server's ids stay the keys. `from` says what a task starts from, which
 * is the one fact that tells Subtitle and Narrate apart at a glance.
 */
export const LANES: {
  id: string
  name: string
  /** For a card too narrow for `line`: Home's cards, and the list on a phone. */
  short: string
  line: string
  from: string
  beta?: boolean
}[] = [
  {
    id: 'subtitle_only',
    name: 'Subtitle',
    short: 'Captions on a video you have',
    line: 'Animated captions on a video you have',
    from: 'From a video',
  },
  {
    id: 'dub',
    name: 'Dub',
    short: 'Your video, in another language',
    line: 'Your video, speaking another language',
    from: 'From a video',
  },
  {
    id: 'recap',
    name: 'Recap',
    short: 'A story told over your whole video',
    line: 'A story told over your whole video',
    from: 'From a video',
  },
  {
    id: 'clip_long_video',
    name: 'Clip',
    short: 'The best moments of a long video',
    line: 'The best moments of a long video',
    from: 'From a long video',
  },
  {
    id: 'narrate',
    name: 'Narrate',
    short: 'Your script, read over your footage',
    line: 'Your script, read over your footage',
    from: 'From a script',
  },
  {
    id: 'explainer',
    name: 'Generate',
    short: 'From an idea, a link or a picture',
    line: 'From an idea, a link or an image',
    from: 'From an idea',
    beta: true,
  },
  //: Only tasks this build knows how to run. A lane the server drops disappears from here too.
].filter((l) => RECIPES.some((r) => r.id === l.id))

/**
 * Open the form for a task, as a new video.
 *
 * A new video, not the last one. The open project is remembered across reloads so a closed
 * tab does not lose work — which meant picking a task landed on step 2 with the *previous*
 * plan already filled in, and no input box, because the screen could see scenes and assumed
 * they were yours.
 */
export function startLane(s: Studio, id: string) {
  s.setProjectId(null)
  s.setRecipe(id)
}

export function Start({ s, onNext }: { s: Studio; onNext: () => void }) {
  //: The task the right-hand card describes: the one being pointed at, if any.
  const [looking, setLooking] = useState<string | null>(null)
  const lane = LANES.find((l) => l.id === looking) ?? null
  const spec = RECIPES.find((r) => r.id === looking)
  const Art = lane ? (RECIPE_ART[lane.id] ?? RECIPE_ART.explainer!) : null

  return (
    <View>
      <div className="st-new">
        <section className="st-pick" aria-label="What are we making">
          <div className="st-title">
            <h1 className="big">What are we making?</h1>
            <p className="lede">Pick one. Only what it needs is asked next.</p>
          </div>
          {/* Choosing *is* continuing. A separate confirm button would make the creator press
              twice to say one thing. */}
          <LaneList
            onPick={(id) => {
              startLane(s, id)
              onNext()
            }}
            onLook={setLooking}
            onGenerate={() => s.go('generate')}
            onSplit={() => s.go('split')}
          />
        </section>

        <section className="card st-form st-preview" aria-live="polite">
          {lane && Art ? (
            <>
              <span className="st-preview-art">
                <Art />
              </span>
              <div className="st-form-head">
                <h2>{lane.name}</h2>
                <p>{spec?.blurb ?? lane.line}</p>
              </div>
              <p className="st-preview-needs">
                <span>You bring</span>
                {spec?.needs ?? lane.from}
              </p>
            </>
          ) : (
            <>
              <div className="st-form-head">
                <h2>Six ways to start</h2>
                <p>Each asks for one thing — a video, a script or an idea — and nothing else.</p>
              </div>
              <ul className="st-preview-groups">
                {GROUPS.map(([from, ids]) => {
                  const names = LANES.filter((l) => ids.includes(l.id)).map((l) => l.name)
                  return names.length ? (
                    <li key={from}>
                      <span>{from}</span>
                      {names.join(' · ')}
                    </li>
                  ) : null
                })}
              </ul>
            </>
          )}
        </section>
      </div>
    </View>
  )
}

/** The tasks by what they start from, for the card before one is pointed at. */
const GROUPS: [string, string[]][] = [
  ['From a video you have', ['subtitle_only', 'dub', 'recap', 'clip_long_video']],
  ['From your script', ['narrate']],
  ['From an idea, a link or a picture', ['explainer']],
]

/**
 * The tasks as a list of choices — Start's whole content, and the left-hand column of the
 * form once one is chosen, where it switches task without leaving the page.
 */
export function LaneList({
  chosen,
  onPick,
  onLook,
  onGenerate,
  onSplit,
  disabled,
}: {
  /** The task whose form is open, drawn as selected. None on Start. */
  chosen?: string
  onPick: (id: string) => void
  /** Which one the pointer or the keyboard is on, for a card that describes it. */
  onLook?: (id: string | null) => void
  /** Generate is its own place — trends, explainers, stories — not one more choice here. */
  onGenerate?: () => void
  /** Splitting makes videos to start from, not a video: a tool beside the tasks, like Generate. */
  onSplit?: () => void
  disabled?: boolean
}) {
  return (
    <>
      <div
        className="st-lanes"
        role={chosen ? 'radiogroup' : 'list'}
        aria-label="Kind of video"
        onMouseLeave={() => onLook?.(null)}
      >
        {LANES.filter((l) => l.id !== 'explainer').map((l) => {
          const on = l.id === chosen
          return (
            <button
              key={l.id}
              type="button"
              role={chosen ? 'radio' : 'listitem'}
              aria-checked={chosen ? on : undefined}
              className="st-lane"
              data-on={on || undefined}
              disabled={disabled}
              onClick={() => (on ? undefined : onPick(l.id))}
              onMouseEnter={() => onLook?.(l.id)}
              onFocus={() => onLook?.(l.id)}
            >
              <span className="st-radio" aria-hidden="true" />
              <span className="st-lane-what">
                <b>
                  {l.name}
                  {l.beta ? <span className="st-beta">Beta</span> : null}
                </b>
                {/* The phone's list says it in fewer words, as the design's phone board does. */}
                <small className="st-lane-line">{l.line}</small>
                <small className="st-lane-short">{l.short}</small>
              </span>
              <span className="st-lane-from">{l.from}</span>
            </button>
          )
        })}
      </div>
      {onGenerate && !GENERATE_PAUSED ? (
        <button type="button" className="st-generate" onClick={onGenerate} disabled={disabled}>
          <span className="st-generate-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18">
              <path
                d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"
                fill="currentColor"
              />
              <path
                d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"
                fill="currentColor"
              />
            </svg>
          </span>
          <span className="st-lane-what">
            <b>Generate something new</b>
            <small>Trends, explainers and stories — from a photo or an idea</small>
          </span>
          <span className="st-generate-go" aria-hidden="true">
            Open
            <svg viewBox="0 0 16 16" width="14" height="14">
              <path
                d="M3 8h10M9 4l4 4-4 4"
                stroke="currentColor"
                strokeWidth="1.6"
                fill="none"
                strokeLinecap="round"
              />
            </svg>
          </span>
        </button>
      ) : null}
      {onSplit ? (
        <button type="button" className="st-generate st-split" onClick={onSplit} disabled={disabled}>
          <span className="st-generate-icon" aria-hidden="true">
            {/* A strip of film with two cuts across it. */}
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none">
              <rect x="2.5" y="7" width="19" height="10" rx="2" stroke="currentColor" strokeWidth="1.6" />
              <path d="M9 4.5v15M15 4.5v15" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </span>
          <span className="st-lane-what">
            <b>Split into episodes</b>
            <small>Cut a long video into parts, to work on one at a time</small>
          </span>
          <span className="st-generate-go" aria-hidden="true">
            Open
            <svg viewBox="0 0 16 16" width="14" height="14">
              <path
                d="M3 8h10M9 4l4 4-4 4"
                stroke="currentColor"
                strokeWidth="1.6"
                fill="none"
                strokeLinecap="round"
              />
            </svg>
          </span>
        </button>
      ) : null}
    </>
  )
}

/**
 * One small drawing per task, in two inks: the grey of the thing you bring and the gold of
 * what Lumina adds — the caption line, the chosen stretch, the spoken line.
 */
export function LaneGlyph({ id, size = 28 }: { id: string; size?: number }) {
  const grey = { stroke: 'currentColor', strokeWidth: 1.5 } as const
  const gold = { stroke: 'var(--accent)', strokeWidth: 1.8, strokeLinecap: 'round' } as const
  return (
    <svg
      className="st-glyph"
      width={size}
      height={size}
      viewBox="0 0 28 28"
      fill="none"
      aria-hidden="true"
    >
      {id === 'subtitle_only' ? (
        <>
          <rect x="7" y="3" width="14" height="22" rx="3" {...grey} />
          <path d="M10 19h8" {...gold} />
        </>
      ) : id === 'dub' ? (
        <>
          <path d="M6 11v6M10 8v12M14 12v4M18 9v10M22 12v4" {...grey} strokeLinecap="round" />
          <circle cx="22" cy="6" r="2.5" fill="var(--accent)" />
        </>
      ) : id === 'clip_long_video' ? (
        <>
          <rect x="3" y="8" width="22" height="12" rx="2.5" {...grey} />
          <rect
            x="10"
            y="8"
            width="7"
            height="12"
            fill="rgba(242,182,90,.25)"
            stroke="var(--accent)"
            strokeWidth="1.5"
          />
        </>
      ) : id === 'narrate' ? (
        <>
          <path d="M6 7h16M6 12h12M6 17h14" {...grey} strokeLinecap="round" />
          <path d="M6 22h6" {...gold} />
        </>
      ) : id === 'split' ? (
        <>
          <rect x="3" y="8" width="22" height="12" rx="2.5" {...grey} />
          <path d="M10.5 5v18M17.5 5v18" {...gold} />
        </>
      ) : id === 'recap' ? (
        <>
          <rect x="3" y="6" width="22" height="14" rx="2.5" {...grey} />
          <path d="M8 24h12" {...grey} strokeLinecap="round" />
          <path d="M10 11.5h8M10 15h5" {...gold} />
        </>
      ) : (
        <>
          <path
            d="M14 3l2.4 7.1L23.5 12l-7.1 2.4L14 21.5l-2.4-7.1L4.5 12l7.1-1.9z"
            {...grey}
            strokeLinejoin="round"
          />
          <circle cx="22" cy="22" r="2.5" fill="var(--accent)" />
        </>
      )}
    </svg>
  )
}

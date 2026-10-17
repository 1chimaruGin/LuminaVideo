/**
 * The pipeline strip.
 *
 * Seven stages as seven icons, lit as each completes. Jobs run for minutes, and the usual
 * alternative — a spinner and a percentage — tells the creator nothing about *what* is
 * happening or how much is left.
 *
 * The labels are there for people who want them, but the strip is designed to be read
 * without them: position says where you are, colour says what is done.
 */
import {
  IconCheck,
  IconDownload,
  IconEar,
  IconFilm,
  IconSpeak,
  IconSend,
  IconSpark,
  IconType,
  IconUpload,
  IconWand,
} from './icons'
import { createPortal } from 'react-dom'

import { stepsFor } from './data'

import type { Studio } from './live'
import { useTopbarSlot } from './Shell'

export type StageState = 'todo' | 'now' | 'done'

/**
 * How each backend stage is drawn. Not an ordering — the server sends the order, because it
 * is the one that runs them.
 */
export const STAGES = [
  { id: 'ingest', label: 'Take in', Icon: IconUpload },
  { id: 'transcribe', label: 'Listen', Icon: IconEar },
  { id: 'analyze', label: 'Find', Icon: IconSpark },
  { id: 'plan', label: 'Plan', Icon: IconWand },
  { id: 'generate', label: 'Picture', Icon: IconFilm },
  { id: 'voice', label: 'Voice', Icon: IconSpeak },
  { id: 'captions', label: 'Words', Icon: IconType },
  { id: 'compose', label: 'Video', Icon: IconDownload },
] as const

export type StageId = (typeof STAGES)[number]['id']

/** A readable label for a stage this build has not been taught to draw. */
function title(id: string): string {
  const words = id.replace(/[_-]+/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** The step after the work: the exported video, which opens the download page. */
export type ExportedStep = {
  state: StageState
  open: () => void
  /** On the download page already. */
  here: boolean
}

/** A step that opens a page: where it goes, and whether that page is on screen. */
export type StepLink = {
  open: () => void
  here: boolean
  /** A name for the step as a link, when the page it opens is not what the stage is called. */
  label?: string
}

export function Pipeline({
  used,
  state,
  exported,
  links,
}: {
  /** Which stages this recipe runs. Others are hidden — not greyed, hidden. */
  used: readonly string[]
  state: Partial<Record<string, StageState>>
  /** Adds the exported video as a last, clickable step. */
  exported?: ExportedStep
  /** Stages that open a page — "Words" opens the editor. The rest stay plain progress. */
  links?: Partial<Record<string, StepLink>>
}) {
  /*
   * Drawn in the order the server gave, and never dropped.
   *
   * This used to filter a local list by `used`, which meant a stage the backend had but this
   * table did not simply vanished: `transcribe` shipped on the server and Subtitle drew three
   * steps for four, with nothing lit for the whole time it was listening. An unknown stage
   * now shows up — unlabelled and generic, but visibly there.
   */
  const shown = used.map(
    (id) => STAGES.find((s) => s.id === id) ?? { id, label: title(id), Icon: IconSpark },
  )

  return (
    <div className="pipeline" role="group" aria-label="Progress">
      {shown.map(({ id, label, Icon }, i) => {
        const at = state[id] ?? 'todo'
        return (
          <span key={id} style={{ display: 'contents' }}>
            {i > 0 ? <i className="pipe-link" /> : null}
            {links?.[id] ? (
              <button
                type="button"
                className="pipe-step pipe-go"
                data-state={at}
                data-here={links[id]!.here || undefined}
                aria-current={links[id]!.here ? 'page' : undefined}
                title={`Open ${(links[id]!.label ?? label).toLowerCase()}`}
                onClick={links[id]!.open}
              >
                <span className="dot">
                  {at === 'done' ? <IconCheck size={17} /> : <Icon size={17} />}
                </span>
                <small>{links[id]!.label ?? label}</small>
              </button>
            ) : (
              <span className="pipe-step" data-state={at} title={label}>
                <span className="dot">
                  {at === 'done' ? <IconCheck size={17} /> : <Icon size={17} />}
                </span>
                <small>{label}</small>
              </span>
            )}
          </span>
        )
      })}
      {/* The only step that is a button: where the exported video is, to watch and download. */}
      {exported ? (
        <span style={{ display: 'contents' }}>
          <i className="pipe-link" />
          <button
            type="button"
            className="pipe-step pipe-go pipe-exported"
            data-state={exported.state}
            data-here={exported.here || undefined}
            aria-current={exported.here ? 'page' : undefined}
            title="Open the exported video to download it"
            onClick={exported.open}
          >
            <span className="dot">
              {exported.state === 'done' ? <IconCheck size={17} /> : <IconSend size={17} />}
            </span>
            <small>Exported</small>
          </button>
        </span>
      ) : null}
    </div>
  )
}

/**
 * The pipeline in the app's slim header, where the editor has it — so moving between the
 * pipeline's pages (Words, Edit, Exported) the strip stays in one place instead of jumping
 * between the header and a box at the top of each page. A page that renders this gets the
 * slim header; see `.topbar:has(.topbar-slot:not(:empty))`.
 */
export function HeaderPipeline({ s }: { s: Studio }) {
  const slot = useTopbarSlot()
  if (!slot) return null
  return createPortal(
    <span className="ed-flow">
      <Pipeline used={s.stages} state={s.progress} exported={s.exported} links={s.stepLinks} />
      <StepOf s={s} />
    </span>,
    slot,
  )
}

/**
 * "Step 2 of 4", under the strip in the header.
 *
 * It sat under the project's name, at the far left, while the steps it counts were in the
 * middle — the count and the thing counted read as two unrelated facts. Under the strip they
 * are one. When the header is too narrow for the strip, the name shows it instead (`.who-step`).
 */
export function StepOf({ s }: { s: Studio }) {
  const steps = stepsFor(s.recipe)
  const step = steps.indexOf(s.screen)
  if (step < 0) return null
  return (
    <small className="ed-step">
      Step {step + 1} of {steps.length}
    </small>
  )
}

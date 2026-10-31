/**
 * Around the subtitle editor's timeline: the bar over it — the edits, the transport, undo and
 * redo on a phone, the keys and the zoom — and the voice's lane, each line's speech drawn where
 * it plays.
 */
import type { ReactNode } from 'react'

import { IconFilmPlus, IconLayers, IconScissors, IconTrash } from '../../icons'
import { Keys, comboText } from '../../Keys'
import type { Cue } from './model'

/** The edits the bar offers, on a lane whose footage can be cut. */
type Edits = {
  onSplit: () => void
  /** Cut the selected words, or else the chosen clip — `words` says which. */
  onCut: () => void
  words: boolean
  canCut: boolean
  onDuplicate: () => void
}

/** Another video after this one, where the lane can join one. */
type Join = { busy: boolean; onAdd: (files: FileList | null) => void }

/** A file picker for videos and their subtitles, emptied after each choice so the same file can be chosen again. */
function AddVideo({ join, children, ...rest }: { join: Join; children: ReactNode } & React.LabelHTMLAttributes<HTMLLabelElement>) {
  return (
    <label {...rest} data-busy={join.busy || undefined}>
      {children}
      <input
        type="file"
        accept="video/*,.srt,.vtt"
        multiple
        hidden
        disabled={join.busy}
        onChange={(e) => {
          join.onAdd(e.target.files)
          e.target.value = ''
        }}
      />
    </label>
  )
}

/**
 * The bar over the timeline. Wide: the edits as words with their keys on the left, the keys and
 * the zoom on the right. On a phone: the edits as icons on the play bar's left, where the
 * toolbar is not, and undo and redo on its right, within a thumb's reach of the edits they take
 * back — the header's undo was the length of the screen away, and redo was not there at all.
 */
export function TimeBar({
  edits,
  join,
  transport,
  history,
  zoom,
  onZoom,
}: {
  edits: Edits | null
  join: Join | null
  transport: ReactNode
  /** Undo and redo on a phone: on every lane, a line or the music dragged out of place is taken
   *  back here too, not only a cut. Absent when there is nothing to take back nor any cut to make. */
  history: { canUndo: boolean; canRedo: boolean; onUndo: () => void; onRedo: () => void } | null
  zoom: number
  onZoom: (zoom: number) => void
}) {
  return (
    <div className="ed2-time-bar">
      <div className="ed2-bar-side">
        {edits ? (
          <>
            <button type="button" className="ed2-tl" onClick={edits.onSplit} title="Split the clip at the playhead (S)">
              Split <kbd>S</kbd>
            </button>
            <button
              type="button"
              className="ed2-tl"
              onClick={edits.onCut}
              disabled={!edits.canCut}
              title={`${edits.words ? 'Cut the selected words' : 'Cut the chosen clip'} (⌫)`}
            >
              Cut <kbd>⌫</kbd>
            </button>
            <button
              type="button"
              className="ed2-tl"
              onClick={edits.onDuplicate}
              title={`Play the chosen clip twice (${comboText('mod+D')})`}
            >
              Duplicate <Keys combo="mod+D" />
            </button>
            <i className="ed2-sep" aria-hidden="true" />
          </>
        ) : null}
        {join ? (
          <AddVideo join={join} className="ed2-tl" title="Another video after this one">
            {join.busy ? 'Adding…' : 'Add Video'}
          </AddVideo>
        ) : null}
      </div>
      {edits ? (
        <span className="ed2-phone-edits">
          <button type="button" aria-label="Split" title="Split the clip at the playhead" onClick={edits.onSplit}>
            <IconScissors size={18} />
          </button>
          <button
            type="button"
            aria-label="Delete"
            title={edits.words ? 'Cut the selected words' : 'Delete the chosen clip'}
            disabled={!edits.canCut}
            onClick={edits.onCut}
          >
            <IconTrash size={18} />
          </button>
          <button type="button" aria-label="Duplicate" title="Play the chosen clip twice" onClick={edits.onDuplicate}>
            <IconLayers size={18} />
          </button>
          {join ? (
            <AddVideo join={join} aria-label="Add a video" title="Another video after this one">
              <IconFilmPlus size={18} />
            </AddVideo>
          ) : null}
        </span>
      ) : null}
      {transport}
      {history ? (
        <span className="ed2-phone-edits ed2-phone-history">
          <button type="button" aria-label="Undo" disabled={!history.canUndo} onClick={history.onUndo}>
            <svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d="M5 6h6a3 3 0 010 6H8M5 6l2.5-2.5M5 6l2.5 2.5"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
          <button type="button" aria-label="Redo" disabled={!history.canRedo} onClick={history.onRedo}>
            <svg width="18" height="18" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d="M11 6H5a3 3 0 000 6h3M11 6L8.5 3.5M11 6L8.5 8.5"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </span>
      ) : null}
      <div className="ed2-bar-side ed2-bar-end">
        <span className="ed2-keys">
          <span>
            <kbd>J</kbd> <kbd>K</kbd> <kbd>L</kbd> shuttle
          </span>
          <span>
            <kbd>←</kbd> <kbd>→</kbd> one frame
          </span>
        </span>
        <button type="button" className="ed2-tl" onClick={() => onZoom(1)} title="The whole video at once">
          Fit
        </button>
        <input
          className="ed2-zoom"
          type="range"
          min={1}
          max={8}
          step={0.5}
          value={zoom}
          onChange={(e) => onZoom(Number(e.target.value))}
          aria-label="Zoom the timeline"
        />
      </div>
    </div>
  )
}

/**
 * The voice's lane: each line's speech where it plays. A dropped line's voice stays where it was
 * dropped until the save lands (`dragged`); while dragged, the timeline moves it (`data-cue`).
 */
export function VoiceLane({
  cues,
  dragged,
  duration,
  hearing,
  working,
  stale,
}: {
  cues: readonly Cue[]
  dragged: { id: string; startMs: number; endMs: number } | null
  duration: number
  /** Whether the voice is what plays, rather than the original. */
  hearing: boolean
  working: boolean
  /** The lines changed since the voice was made. */
  stale: boolean
}) {
  return (
    <div className="ed2-voice-lane" data-off={!hearing || undefined} data-working={working || undefined}>
      {cues.map((c) => {
        const t = dragged?.id === c.id ? dragged : c
        return (
          <span
            key={c.id}
            data-cue={c.id}
            className="ed-voice-line"
            data-stale={stale || undefined}
            style={{
              left: `${(t.startMs / Math.max(duration, 1)) * 100}%`,
              width: `${((t.endMs - t.startMs) / Math.max(duration, 1)) * 100}%`,
            }}
            title={c.text}
          />
        )
      })}
    </div>
  )
}

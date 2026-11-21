/**
 * Export, with the file's size and quality, and — where this browser can make it — where it is
 * made: pressing it opens them, with the button that makes the video under them, as an export
 * dialog does in every editor, so the choice is seen before anything is spent.
 *
 * Made in this browser, the panel is where its progress shows and where it ends: saved to the
 * creator's downloads, or, for a video only the server can draw yet, sent there instead.
 */
import type { ReactNode } from 'react'

import { useFit, usePopover } from '../../popover'
import type { ExportQuality, ExportResolution, ExportWhere, MakingHere } from '../../exports'

const SIZES: { id: ExportResolution; name: string; hint: string }[] = [
  { id: null, name: 'Full', hint: 'As large as your video — never enlarged' },
  { id: 720, name: '720p', hint: 'Quicker to make, and a smaller file' },
]

const QUALITIES: { id: ExportQuality; name: string; hint: string }[] = [
  { id: 'smaller', name: 'Smaller', hint: 'About half the file, a little softer' },
  { id: 'recommended', name: 'Recommended', hint: 'Sharp, at a size every platform takes' },
  { id: 'best', name: 'Best', hint: 'The most detail, about half again the file' },
]

const WHERES: { id: ExportWhere; name: string; hint: string }[] = [
  { id: 'server', name: 'Our server', hint: 'Made for you — you can close this tab' },
  { id: 'browser', name: 'This browser', hint: 'Free. Made on this computer and saved to it — keep this tab open' },
]

const percent = (done: number) => `${Math.round(Math.min(1, Math.max(0, done)) * 100)}%`

export function ExportMenu({
  held,
  why,
  credits,
  resolution,
  quality,
  onResolution,
  onQuality,
  onExport,
  offered,
  where,
  onWhere,
  making,
  onServer,
  onDone,
  onStop,
}: {
  /** Why it cannot export yet, in place of the button's words; null when it can. */
  held: string | null
  /** The button's title when it can. */
  why: string
  credits: ReactNode
  resolution: ExportResolution
  quality: ExportQuality
  onResolution: (r: ExportResolution) => void
  onQuality: (q: ExportQuality) => void
  onExport: () => void
  /** Whether this browser can make this video — and so whether "where" is a choice. */
  offered: boolean
  where: ExportWhere
  onWhere: (w: ExportWhere) => void
  /** An export being made here, or how the last one ended. */
  making: MakingHere | null
  /** Make it on the server instead — for one only the server can draw. */
  onServer: () => void
  /** Put away how the last one ended. */
  onDone: () => void
  /** Stop one being made here. */
  onStop: () => void
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open, 'right')
  const size = SIZES.find((x) => x.id === resolution) ?? SIZES[0]!
  const look = QUALITIES.find((x) => x.id === quality) ?? QUALITIES[1]!
  const place = WHERES.find((x) => x.id === where) ?? WHERES[0]!
  const busy = making?.stage === 'preparing' || making?.stage === 'making'
  const here = where === 'browser'
  const price = here ? <>free</> : <span className="ed2-num">{credits}</span>
  return (
    <div className="ed2-export-at" ref={root}>
      <button
        type="button"
        className="ui-go tk-next ed2-export"
        title={held ?? why}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        disabled={Boolean(held)}
      >
        {held ??
          (busy ? (
            <>Making… {making.stage === 'making' ? percent(making.done) : ''}</>
          ) : (
            <>
              Export · <span className="ed2-num">{credits}</span>
            </>
          ))}
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="ed2-export-menu" role="dialog" aria-label="Export">
          {offered ? (
            <div className="ed2-export-row" role="radiogroup" aria-label="Where">
              <span>Where</span>
              <div className="ed2-seg">
                {WHERES.map((x) => (
                  <button
                    key={x.id}
                    type="button"
                    role="radio"
                    aria-checked={x.id === where}
                    disabled={busy}
                    onClick={() => onWhere(x.id)}
                  >
                    {x.name}
                  </button>
                ))}
              </div>
              <small>{place.hint}</small>
            </div>
          ) : null}
          <div className="ed2-export-row" role="radiogroup" aria-label="Size">
            <span>Size</span>
            <div className="ed2-seg">
              {SIZES.map((x) => (
                <button
                  key={x.name}
                  type="button"
                  role="radio"
                  aria-checked={x.id === resolution}
                  disabled={busy}
                  onClick={() => onResolution(x.id)}
                >
                  {x.name}
                </button>
              ))}
            </div>
            <small>{size.hint}</small>
          </div>
          <div className="ed2-export-row" role="radiogroup" aria-label="Quality">
            <span>Quality</span>
            <div className="ed2-seg">
              {QUALITIES.map((x) => (
                <button
                  key={x.id}
                  type="button"
                  role="radio"
                  aria-checked={x.id === quality}
                  disabled={busy}
                  onClick={() => onQuality(x.id)}
                >
                  {x.name}
                </button>
              ))}
            </div>
            <small>{look.hint}</small>
          </div>
          {busy ? (
            <div className="ed2-export-making" role="status">
              <span>
                {making.stage === 'preparing'
                  ? 'Getting the captions and sound ready…'
                  : `Making the video here… ${percent(making.done)}`}
              </span>
              <i style={{ ['--done' as string]: making.stage === 'making' ? making.done : 0 }} />
              <small>Keep this tab open until it is saved.</small>
              <button type="button" className="linky" onClick={onStop}>
                Stop
              </button>
            </div>
          ) : making?.stage === 'saved' ? (
            <div className="ed2-export-making" role="status">
              <span>{making.to === 'file' ? `Saved as ${making.name}.` : 'Saved to your downloads.'}</span>
              <button type="button" className="ui-go ed2-export-go" onClick={onDone}>
                Done
              </button>
            </div>
          ) : making?.stage === 'failed' ? (
            <div className="ed2-export-making" role="alert">
              <span>{making.message}</span>
              {/* Whatever stopped it here, the server can make it: one press, its price shown. */}
              <button
                type="button"
                className="ui-go ed2-export-go"
                onClick={() => {
                  setOpen(false)
                  onServer()
                }}
              >
                Export on our server · <span className="ed2-num">{credits}</span>
              </button>
              <button type="button" className="linky" onClick={onDone}>
                Back
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="ui-go ed2-export-go"
              onClick={() => {
                //: Made here, the panel stays open: it is where the progress shows.
                if (!here) setOpen(false)
                onExport()
              }}
            >
              Export · {price}
            </button>
          )}
        </div>
      ) : null}
    </div>
  )
}

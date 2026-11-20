/**
 * Export, with the file's size and quality: pressing it opens them, with the button that makes
 * the video under them — as an export dialog does in every editor, so the choice is seen
 * before the credits are spent rather than found afterwards.
 */
import type { ReactNode } from 'react'

import { useFit, usePopover } from '../../popover'
import type { ExportQuality, ExportResolution } from '../../exports'

const SIZES: { id: ExportResolution; name: string; hint: string }[] = [
  { id: null, name: 'Full', hint: 'As large as your video — never enlarged' },
  { id: 720, name: '720p', hint: 'Quicker to make, and a smaller file' },
]

const QUALITIES: { id: ExportQuality; name: string; hint: string }[] = [
  { id: 'smaller', name: 'Smaller', hint: 'About half the file, a little softer' },
  { id: 'recommended', name: 'Recommended', hint: 'Sharp, at a size every platform takes' },
  { id: 'best', name: 'Best', hint: 'The most detail, about half again the file' },
]

export function ExportMenu({
  held,
  why,
  credits,
  resolution,
  quality,
  onResolution,
  onQuality,
  onExport,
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
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open, 'right')
  const size = SIZES.find((x) => x.id === resolution) ?? SIZES[0]!
  const look = QUALITIES.find((x) => x.id === quality) ?? QUALITIES[1]!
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
        {held ?? (
          <>
            Export · <span className="ed2-num">{credits}</span>
          </>
        )}
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="ed2-export-menu" role="dialog" aria-label="Export">
          <div className="ed2-export-row" role="radiogroup" aria-label="Size">
            <span>Size</span>
            <div className="ed2-seg">
              {SIZES.map((x) => (
                <button
                  key={x.name}
                  type="button"
                  role="radio"
                  aria-checked={x.id === resolution}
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
                  onClick={() => onQuality(x.id)}
                >
                  {x.name}
                </button>
              ))}
            </div>
            <small>{look.hint}</small>
          </div>
          <button
            type="button"
            className="ui-go ed2-export-go"
            onClick={() => {
              setOpen(false)
              onExport()
            }}
          >
            Export · <span className="ed2-num">{credits}</span>
          </button>
        </div>
      ) : null}
    </div>
  )
}

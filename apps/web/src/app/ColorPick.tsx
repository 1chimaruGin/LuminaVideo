/**
 * A colour, chosen in a menu that opens inward over the page — like the ratio and style
 * pickers.
 *
 * Not `<input type="color">`: its picker is the browser's own, placed by the browser, and on
 * Linux Chrome opens it to the right of the swatch — off the edge of the window for the
 * swatches in the editor's right-hand panel, with half of it unreachable.
 */
import { useEffect, useRef, useState } from 'react'
import { HexColorPicker } from 'react-colorful'

import { useFit, usePopover } from './popover'

//: The colours people reach for on a caption: white, the house amber, and a handful of clear
//: hues that read on footage.
const PRESETS = ['#ffffff', '#ffc36b', '#ffd84d', '#ff8a3d', '#ff5c5c', '#ff6fb5', '#b07cff', '#4db8ff', '#4cd38a', '#000000']
const HEX = /^#[0-9a-f]{6}$/i

/** No colour at all — an outline, plate or shadow turned off. Sent as is to the server. */
export const NONE = 'none'

export function ColorPick({
  value,
  onChange,
  label,
  align = 'right',
  disabled = false,
  none = false,
}: {
  value: string
  onChange: (hex: string) => void
  label: string
  /** Which edge the menu lines up with — the one away from the window's nearer edge. */
  align?: 'left' | 'right'
  disabled?: boolean
  /** Offer "no colour": CapCut's crossed-out swatch. Where a colour can be off, not just changed. */
  none?: boolean
}) {
  const { open, setOpen, root } = usePopover()
  //: `align` is the edge it prefers; it opens the other way when that would leave the panel.
  const fit = useFit(open, align)
  //: What the picker shows while dragging. Saved a moment after the drag rests rather than on
  //: every pixel of it — a drag is dozens of changes and only the last one is meant.
  const [draft, setDraft] = useState(value)
  const [typed, setTyped] = useState(value)
  useEffect(() => {
    setDraft(value)
    setTyped(value)
  }, [value])
  const timer = useRef<number | null>(null)
  const commit = (hex: string, now = false) => {
    setDraft(hex)
    setTyped(hex)
    if (timer.current) window.clearTimeout(timer.current)
    if (now) onChange(hex)
    else timer.current = window.setTimeout(() => onChange(hex), 200)
  }
  useEffect(() => () => {
    if (timer.current) window.clearTimeout(timer.current)
  }, [])

  return (
    <div className="colour" ref={root}>
      <button
        type="button"
        className="colour-now"
        aria-label={label}
        aria-expanded={open}
        title={label}
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
      >
        {draft === NONE ? <i className="colour-none" /> : <i style={{ background: draft }} />}
      </button>
      {open && !disabled ? (
        <div
          ref={fit.menu}
          className="colour-menu"
          data-align={fit.side}
          role="dialog"
          aria-label={label}
        >
          {/* The picker needs a colour to sit on; "none" has none, so it starts from black. */}
          <HexColorPicker color={HEX.test(draft) ? draft : '#000000'} onChange={(hex) => commit(hex)} />
          <div className="colour-presets">
            {none ? (
              <button
                type="button"
                className="colour-none"
                aria-label="None"
                title="None"
                aria-pressed={draft === NONE}
                onClick={() => commit(NONE, true)}
              />
            ) : null}
            {PRESETS.map((hex) => (
              <button
                key={hex}
                type="button"
                aria-label={hex}
                aria-pressed={draft.toLowerCase() === hex}
                style={{ background: hex }}
                onClick={() => commit(hex, true)}
              />
            ))}
          </div>
          <input
            className="colour-hex"
            aria-label="Hex colour"
            value={typed === NONE ? '' : typed}
            placeholder={typed === NONE ? 'None' : undefined}
            maxLength={7}
            spellCheck={false}
            onChange={(e) => {
              const raw = e.target.value.trim()
              const hex = raw.startsWith('#') ? raw : `#${raw}`
              setTyped(raw)
              if (HEX.test(hex)) commit(hex.toLowerCase())
            }}
          />
        </div>
      ) : null}
    </div>
  )
}

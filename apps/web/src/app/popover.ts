/**
 * A menu that closes on a click outside it or on Escape — the ratio, style, effect and colour
 * pickers, and Keep as-is.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

export function usePopover() {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const away = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    window.addEventListener('pointerdown', away)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('pointerdown', away)
      window.removeEventListener('keydown', key)
    }
  }, [open])
  return { open, setOpen, root }
}

/** The part of the page a menu has to stay inside: its nearest clipping or scrolling
 *  ancestor, cut to the window. */
function boundsOf(el: HTMLElement): { left: number; right: number } {
  let left = 0
  let right = window.innerWidth
  for (let at = el.parentElement; at; at = at.parentElement) {
    if (getComputedStyle(at).overflowX !== 'visible') {
      const box = at.getBoundingClientRect()
      left = Math.max(left, box.left)
      right = Math.min(right, box.right)
      break
    }
  }
  return { left, right }
}

/**
 * Which edge of its button a menu lines up with, so it opens into the room there is.
 *
 * A menu hung off the left edge of a button near the right of a panel ran past the panel and
 * gave it a sideways scrollbar. Measured as it opens — before it is painted, so it never
 * shows on the wrong side first. `prefer` is the edge it lines up with when both fit; it
 * flips to the other only when the preferred one would overflow and the other would not.
 *
 * `side` names the button edge the menu lines up with: "left" opens rightward, "right" opens
 * leftward. Put `ref={menu}` and `data-side={side}` on the menu; the CSS does the rest.
 */
export function useFit(open: boolean, prefer: 'left' | 'right' = 'left') {
  const menu = useRef<HTMLDivElement>(null)
  const [side, setSide] = useState<'left' | 'right'>(prefer)
  useLayoutEffect(() => {
    if (!open) {
      setSide(prefer)
      return
    }
    const el = menu.current
    const anchor = el?.offsetParent
    if (!el || !anchor) return
    const width = el.getBoundingClientRect().width
    const from = anchor.getBoundingClientRect()
    const room = boundsOf(el)
    const fits = (edge: 'left' | 'right') =>
      edge === 'left'
        ? from.left + width <= room.right - 8
        : from.right - width >= room.left + 8
    const other = prefer === 'left' ? 'right' : 'left'
    setSide(!fits(prefer) && fits(other) ? other : prefer)
  }, [open, prefer])
  return { menu, side }
}

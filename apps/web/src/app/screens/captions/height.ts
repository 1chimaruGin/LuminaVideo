/**
 * How the editor shares the screen's height: all of what is under the bar, and the timeline's
 * share of that dragged by the creator.
 *
 * A 9:16 frame is sized by height alone, so every pixel above or below it is a pixel off the
 * picture. On a 1080p screen the editor used to leave it about 385 px: the page reserved a
 * guessed 280 px for what sits above the editor, and the timeline kept a fixed 236 px.
 */
import { useCallback, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject } from 'react'

import { clamp, zoomOf } from './model'

//: The timeline as it was before it could be dragged: every lane, the music one included.
export const TIME_DEFAULT = 236
//: The bar, the ruler and the captions lane — the lanes under it are cut off, never the
//: captions, which are what this editor is for.
export const TIME_MIN = 112
//: Never more than this share of the editor: the picture is what the timeline is beside.
export const TIME_MOST = 0.6
//: One press of an arrow key on the handle.
export const TIME_STEP = 16

//: Where this browser keeps the timeline's height: a convenience, like the dead-air sliders.
//: Storage can be missing or refuse (a private window); the default is then used.
const TIME_KEY = 'lumina.editor.timeline'

/** The timeline height allowed in an editor this tall: at least the captions lane, at most
 *  `TIME_MOST` of the editor. */
export function timelineHeight(wanted: number, editor: number): number {
  return Math.round(clamp(wanted, TIME_MIN, Math.max(TIME_MIN, editor * TIME_MOST)))
}

function savedHeight(): number | null {
  try {
    const raw = Number(window.localStorage.getItem(TIME_KEY))
    return Number.isFinite(raw) && raw > 0 ? raw : null
  } catch {
    //: Unreadable or unavailable: the default.
    return null
  }
}

function saveHeight(px: number | null): void {
  try {
    if (px === null) window.localStorage.removeItem(TIME_KEY)
    else window.localStorage.setItem(TIME_KEY, String(px))
  } catch {
    //: Not kept for next time; this visit still uses it.
  }
}

/**
 * Makes the editor as tall as the window leaves it below what stands above it.
 *
 * Measured rather than written into the stylesheet: what stands above changes (the bar wraps
 * on a narrower window, a note about removed footage appears over it), and a guess either
 * wastes the difference or pushes the editor's bottom off the screen. `offsetTop` rather than
 * the bounding box, so neither the page's scroll nor its entrance animation is counted.
 */
export function useFillBelow(editor: RefObject<HTMLElement | null>): void {
  useLayoutEffect(() => {
    const el = editor.current
    if (!el) return
    const place = () => {
      let top = 0
      for (let n: HTMLElement | null = el; n; n = n.offsetParent as HTMLElement | null) top += n.offsetTop
      el.style.setProperty('--ed2-top', `${top}px`)
    }
    place()
    const watch = new ResizeObserver(place)
    let above = el.previousElementSibling
    for (; above; above = above.previousElementSibling) watch.observe(above)
    window.addEventListener('resize', place)
    return () => {
      watch.disconnect()
      window.removeEventListener('resize', place)
    }
  }, [editor])
}

/**
 * The timeline's height, and the handle that changes it: drag its top edge, or focus the
 * handle and use the arrow keys. A double click puts it back. `null` until the creator moves
 * it, so the stylesheet's own height (and the phone layout's) applies.
 */
export function useTimelineHeight(editor: RefObject<HTMLElement | null>) {
  const [height, setHeight] = useState<number | null>(savedHeight)
  const drag = useRef<{ y: number; from: number; zoom: number } | null>(null)

  //: All in the editor's own pixels (`zoomOf`): `clientHeight` and `offsetHeight` are in them,
  //: the pointer's `clientY` is not.
  const room = () => editor.current?.clientHeight ?? window.innerHeight
  const now = (el: HTMLElement) => el.parentElement?.offsetHeight ?? TIME_DEFAULT

  const settle = useCallback((px: number | null) => {
    setHeight(px)
    saveHeight(px)
  }, [])

  const grip = {
    role: 'separator',
    'aria-orientation': 'horizontal' as const,
    'aria-label': 'Timeline height',
    'aria-valuenow': height ?? TIME_DEFAULT,
    'aria-valuemin': TIME_MIN,
    tabIndex: 0,
    title: 'Drag to resize the timeline · double-click to reset',
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      if (e.button !== 0) return
      e.preventDefault()
      e.currentTarget.setPointerCapture(e.pointerId)
      drag.current = { y: e.clientY, from: now(e.currentTarget), zoom: zoomOf(e.currentTarget) }
    },
    onPointerMove: (e: PointerEvent<HTMLElement>) => {
      const d = drag.current
      if (!d) return
      //: Up makes it taller: the handle is the timeline's top edge.
      setHeight(timelineHeight(d.from + (d.y - e.clientY) / d.zoom, room()))
    },
    onPointerUp: (e: PointerEvent<HTMLElement>) => {
      if (!drag.current) return
      drag.current = null
      settle(timelineHeight(now(e.currentTarget), room()))
    },
    onPointerCancel: () => {
      drag.current = null
    },
    onDoubleClick: () => settle(null),
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      const by = e.key === 'ArrowUp' ? TIME_STEP : e.key === 'ArrowDown' ? -TIME_STEP : 0
      if (!by) return
      e.preventDefault()
      e.stopPropagation()
      settle(timelineHeight(now(e.currentTarget) + by, room()))
    },
  }

  return { height, grip }
}

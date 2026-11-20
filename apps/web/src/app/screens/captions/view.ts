/**
 * How close the editor is looking — a magnifier on the preview, not the export.
 *
 * Enlarges the frame itself (not a CSS transform), so every caption, layer, blur box and handle
 * stays where it belongs and every drag keeps working; the stage scrolls once it is bigger than
 * the space it has. Ctrl/⌘ + scroll — which is what a trackpad pinch sends — zooms it around
 * the pointer.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import { clamp, zoomOf } from './model'

//: From the frame as it fits up to four times that, in quarter steps from the buttons.
export const VIEW_MAX = 4

export function useViewZoom() {
  const [view, setView] = useState(1)
  const viewNow = useRef(1)
  viewNow.current = view
  //: The scrolling box the frame grows inside.
  const fit = useRef<HTMLDivElement>(null)
  const anchor = useRef<{ x: number; y: number; ratio: number } | null>(null)
  const zoomView = useCallback((next: number, at?: { x: number; y: number }) => {
    const to = clamp(Math.round(next * 100) / 100, 1, VIEW_MAX)
    const el = fit.current
    if (el && to !== viewNow.current) {
      //: Keep the point under the pointer (or the middle) where it is as the view grows.
      const x = at?.x ?? el.clientWidth / 2
      const y = at?.y ?? el.clientHeight / 2
      anchor.current = { x, y, ratio: to / viewNow.current }
    }
    setView(to)
  }, [])
  useEffect(() => {
    const el = fit.current
    const a = anchor.current
    if (!el || !a) return
    anchor.current = null
    el.scrollLeft = (el.scrollLeft + a.x) * a.ratio - a.x
    el.scrollTop = (el.scrollTop + a.y) * a.ratio - a.y
  }, [view])
  useEffect(() => {
    const el = fit.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return
      e.preventDefault()
      //: Where the pointer is, in the box's own pixels — what its scroll is in (`zoomOf`).
      const box = el.getBoundingClientRect()
      const z = zoomOf(el)
      zoomView(viewNow.current * Math.exp(-e.deltaY * 0.0025), {
        x: (e.clientX - box.left) / z,
        y: (e.clientY - box.top) / z,
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [zoomView])
  return { view, viewNow, fit, zoomView }
}

/**
 * Whether to go light on the network.
 *
 * True when the browser says data is being saved, or the connection is 2G or 3G. Then the
 * Studio skips what is only decoration — a Theme's full photo, clips that play on their own —
 * and keeps everything that is the work. Read live: a phone that walks out of Wi-Fi changes it.
 *
 * Only Chromium browsers report a connection; elsewhere this is false, which is the right
 * guess for a desktop.
 */
import { useSyncExternalStore } from 'react'

type Connection = EventTarget & { saveData?: boolean; effectiveType?: string }

const connection = (): Connection | undefined =>
  (navigator as Navigator & { connection?: Connection }).connection

export function isLight(): boolean {
  const c = connection()
  return Boolean(c?.saveData) || /(^|-)(2g|3g)$/.test(c?.effectiveType ?? '')
}

function subscribe(changed: () => void) {
  const c = connection()
  c?.addEventListener('change', changed)
  return () => c?.removeEventListener('change', changed)
}

export function useLight(): boolean {
  return useSyncExternalStore(subscribe, isLight, () => false)
}

/** Whether the creator asked for less motion. Animations that only decorate stop. */
export function prefersStill(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
}

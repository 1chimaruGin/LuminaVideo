/**
 * Shortcuts, written the way this computer writes them.
 *
 * Every shortcut here listens for Ctrl and ⌘ alike, but a hint has to name one: ⌘ means
 * nothing on Windows, where the key is Ctrl. A combo is written once — `mod+K`,
 * `shift+mod+Z` — and drawn as separate key caps, so "Ctrl" and "K" read as two keys to
 * press together rather than one strange symbol.
 */
import { Fragment } from 'react'

/** A Mac (or iPad with a keyboard): its shortcuts say ⌘ where everyone else's say Ctrl. */
export const IS_MAC =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent)

const NAMES: Record<string, string> = IS_MAC
  ? { mod: '⌘', shift: '⇧', alt: '⌥' }
  : { mod: 'Ctrl', shift: 'Shift', alt: 'Alt' }

/** The keys of a combo, in order: `shift+mod+Z` → Shift, Ctrl, Z (or ⇧ ⌘ Z on a Mac). */
export function keysOf(combo: string): string[] {
  return combo.split('+').map((k) => NAMES[k.toLowerCase()] ?? k)
}

/** A combo as text, for a tooltip: "Ctrl+Z", or "⌘Z" on a Mac. */
export function comboText(combo: string): string {
  return keysOf(combo).join(IS_MAC ? '' : '+')
}

/** A combo as key caps. */
export function Keys({ combo }: { combo: string }) {
  return (
    <span className="keys" aria-label={comboText(combo)}>
      {keysOf(combo).map((k, i) => (
        <Fragment key={i}>
          <kbd aria-hidden="true">{k}</kbd>
        </Fragment>
      ))}
    </span>
  )
}

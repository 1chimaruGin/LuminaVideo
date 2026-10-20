/**
 * "Do anything" — the editor's command bar, on ⌘K / Ctrl+K.
 *
 * An editor with this many controls cannot put all of them in reach of the eye at once, and
 * hunting a panel for "split" is the slow part of editing. Typing what you want and pressing
 * Enter is the fast part, and it is how the tools people already like work. Every command here
 * is something the editor can already do; this only finds it.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { Keys } from './Keys'

export type Command = {
  id: string
  /** What it does, as the creator would say it. */
  label: string
  /** Which group it is listed under. */
  group: string
  /** A key that does the same thing, shown so the fast way is learned. */
  keys?: string
  /** A short fact beside it — "4 found", "0:12". */
  hint?: string
  run: () => void
}

/** Every letter of the query, in order, somewhere in the label — the way command bars match. */
function score(label: string, query: string): number {
  if (!query) return 1
  const l = label.toLowerCase()
  const q = query.toLowerCase().trim()
  if (!q) return 1
  if (l.includes(q)) return 100 - l.indexOf(q)
  let at = 0
  for (const ch of q) {
    at = l.indexOf(ch, at)
    if (at < 0) return 0
    at += 1
  }
  return 10
}

export function CommandBar({ commands, onClose }: { commands: Command[]; onClose: () => void }) {
  const [query, setQuery] = useState('')
  const [at, setAt] = useState(0)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => input.current?.focus(), [])

  const found = useMemo(
    () =>
      commands
        .map((c) => ({ c, s: score(c.label, query) }))
        .filter((x) => x.s > 0)
        .sort((a, b) => b.s - a.s)
        .map((x) => x.c)
        .slice(0, 12),
    [commands, query],
  )
  useEffect(() => setAt(0), [query])

  const go = (c: Command | undefined) => {
    if (!c) return
    onClose()
    c.run()
  }

  let group = ''
  return (
    <div className="cmdk-scrim" onPointerDown={onClose}>
      <div
        className="cmdk"
        role="dialog"
        aria-label="Commands"
        onPointerDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault()
            onClose()
          } else if (e.key === 'ArrowDown') {
            e.preventDefault()
            setAt((i) => Math.min(found.length - 1, i + 1))
          } else if (e.key === 'ArrowUp') {
            e.preventDefault()
            setAt((i) => Math.max(0, i - 1))
          } else if (e.key === 'Enter') {
            e.preventDefault()
            go(found[at])
          }
        }}
      >
        <label className="cmdk-in">
          <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <circle cx="7" cy="7" r="5" stroke="currentColor" strokeWidth="1.5" />
            <path d="M11 11l3.5 3.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
          <input
            ref={input}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Split, cut pauses, add text, go to a line…"
            aria-label="Command"
          />
          <kbd>Esc</kbd>
        </label>
        <div className="cmdk-list" role="listbox">
          {found.length ? (
            found.map((c, i) => {
              const head = c.group !== group ? c.group : null
              group = c.group
              return (
                <div key={c.id}>
                  {head ? <div className="cmdk-group">{head}</div> : null}
                  <button
                    type="button"
                    role="option"
                    aria-selected={i === at}
                    className="cmdk-item"
                    onPointerEnter={() => setAt(i)}
                    onClick={() => go(c)}
                  >
                    <span>{c.label}</span>
                    {c.hint ? <small>{c.hint}</small> : null}
                    {c.keys ? <Keys combo={c.keys} /> : null}
                  </button>
                </div>
              )
            })
          ) : (
            <p className="cmdk-none">Nothing matches that.</p>
          )}
        </div>
        <div className="cmdk-foot">
          <span>
            <kbd>↑</kbd> <kbd>↓</kbd> choose
          </span>
          <span>
            <kbd>↵</kbd> do it
          </span>
        </div>
      </div>
    </div>
  )
}

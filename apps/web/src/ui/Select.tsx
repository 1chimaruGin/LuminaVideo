/**
 * A dropdown drawn by the app, not by the operating system.
 *
 * A native `<select>` opens a list the browser draws in the system's own look: on Windows a
 * pale panel that ignores the page's colours, with the page's white text on it — unreadable.
 * This one opens the Studio's own dark glass menu, the same as the voice picker: groups, a
 * search box when the list is long, the chosen row ticked, and the keyboard working as in a
 * native one (arrows, Enter, Escape, Home and End).
 */
import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'

import { IconCheck, IconDown } from './icons'

export type Choice = {
  value: string
  label: string
  /** A second line, quieter: "Burmese" under "မြန်မာ". */
  hint?: string
  /** The script the label is in, so it is set in its own font. */
  lang?: string
  /** Listed, with its reason in `hint`, but not pickable. */
  disabled?: boolean
}

export type ChoiceGroup = { label?: string; choices: Choice[] }

/** Longer than this, the menu opens with a search box. */
const SEARCH_FROM = 10

export function Select({
  value,
  groups,
  onChange,
  label,
  className = '',
  children,
}: {
  value: string
  groups: ChoiceGroup[]
  onChange: (value: string) => void
  /** What is being chosen, for screen readers: "Language". */
  label: string
  /** The look of the closed button, from the screen it sits in. */
  className?: string
  /** Drawn in the button before the chosen label: a face, an icon. */
  children?: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const [find, setFind] = useState('')
  const [active, setActive] = useState(0)
  const [place, setPlace] = useState<CSSProperties>({})
  const menu = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const id = useId()

  const all = useMemo(() => groups.flatMap((g) => g.choices), [groups])
  const current = all.find((c) => c.value === value)
  const q = find.trim().toLowerCase()
  const shown = useMemo(
    () =>
      groups
        .map((g) => ({
          ...g,
          choices: q
            ? g.choices.filter((c) => `${c.label} ${c.hint ?? ''}`.toLowerCase().includes(q))
            : g.choices,
        }))
        .filter((g) => g.choices.length),
    [groups, q],
  )
  const flat = useMemo(() => shown.flatMap((g) => g.choices), [shown])
  const pickable = (i: number) => Boolean(flat[i] && !flat[i]!.disabled)
  /** The next row the keyboard can land on, from `from` in direction `by`. */
  const nextFrom = (from: number, by: 1 | -1) => {
    for (let i = from + by; i >= 0 && i < flat.length; i += by) if (pickable(i)) return i
    return from
  }

  const close = (refocus = true) => {
    setOpen(false)
    setFind('')
    if (refocus) button.current?.focus()
  }
  const pick = (c: Choice) => {
    onChange(c.value)
    close()
  }
  const show = () => {
    setActive(
      Math.max(
        0,
        all.findIndex((c) => c.value === value),
      ),
    )
    setOpen(true)
  }

  //: Placed against the button on the page's top layer, so no panel or footer can cover it or
  //: cut it off; upwards when there is more room above, and kept on the screen.
  useLayoutEffect(() => {
    if (!open) return
    const where = () => {
      const r = button.current?.getBoundingClientRect()
      if (!r) return
      const width = Math.min(Math.max(r.width, 240), 340, window.innerWidth - 32)
      const left = Math.min(Math.max(16, r.right - width), window.innerWidth - width - 16)
      const below = window.innerHeight - r.bottom - 16
      const above = r.top - 16
      const up = below < 300 && above > below
      setPlace({
        left,
        width,
        maxHeight: Math.min(360, (up ? above : below) - 6),
        ...(up ? { bottom: window.innerHeight - r.top + 6 } : { top: r.bottom + 6 }),
      })
    }
    where()
    window.addEventListener('resize', where)
    window.addEventListener('scroll', where, true)
    return () => {
      window.removeEventListener('resize', where)
      window.removeEventListener('scroll', where, true)
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    const away = (e: MouseEvent) => {
      const t = e.target as Node
      if (!box.current?.contains(t) && !menu.current?.contains(t)) close(false)
    }
    document.addEventListener('mousedown', away)
    return () => document.removeEventListener('mousedown', away)
  }, [open])

  //: The row the keyboard is on stays in view.
  useEffect(() => {
    if (!open) return
    list.current?.querySelector(`[data-k="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [open, active])

  const keys = (e: React.KeyboardEvent) => {
    if (!open) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
        e.preventDefault()
        show()
      }
      return
    }
    const last = flat.length - 1
    if (e.key === 'Escape') {
      e.preventDefault()
      close()
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => nextFrom(Math.min(a, last), 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => nextFrom(a, -1))
    } else if (e.key === 'Home') {
      e.preventDefault()
      setActive(nextFrom(-1, 1))
    } else if (e.key === 'End') {
      e.preventDefault()
      setActive(nextFrom(flat.length, -1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const c = flat[active]
      if (c && !c.disabled) pick(c)
    } else if (e.key === 'Tab') {
      close(false)
    }
  }

  let k = -1
  return (
    <div className="ui-select" ref={box} onKeyDown={keys}>
      <button
        ref={button}
        type="button"
        className={`ui-select-btn ${className}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? `${id}-list` : undefined}
        aria-label={`${label}: ${current?.label ?? 'none'}`}
        onClick={() => (open ? close() : show())}
      >
        {children}
        <span className="ui-select-now" lang={current?.lang}>
          {current?.label ?? 'Choose'}
        </span>
        <IconDown />
      </button>
      {open
        ? createPortal(
            <div className="ui-menu" ref={menu} style={place} onKeyDown={keys}>
              {all.length > SEARCH_FROM ? (
                <input
                  autoFocus
                  className="ui-menu-find"
                  value={find}
                  placeholder="Search"
                  aria-label={`Search ${label.toLowerCase()}`}
                  onChange={(e) => {
                    setFind(e.target.value)
                    setActive(0)
                  }}
                />
              ) : null}
              <div
                className="ui-menu-list"
                id={`${id}-list`}
                role="listbox"
                aria-label={label}
                ref={list}
                tabIndex={-1}
              >
                {shown.map((g, gi) => (
                  <div key={g.label ?? gi} role="group" aria-label={g.label}>
                    {g.label ? <small className="ui-menu-head">{g.label}</small> : null}
                    {g.choices.map((c) => {
                      k += 1
                      const at = k
                      return (
                        <button
                          key={c.value}
                          type="button"
                          role="option"
                          className="ui-opt"
                          data-k={at}
                          data-active={at === active || undefined}
                          aria-selected={c.value === value}
                          aria-disabled={c.disabled || undefined}
                          disabled={c.disabled}
                          onMouseEnter={() => !c.disabled && setActive(at)}
                          onClick={() => !c.disabled && pick(c)}
                        >
                          <span>
                            <b lang={c.lang}>{c.label}</b>
                            {c.hint ? <small>{c.hint}</small> : null}
                          </span>
                          {c.value === value ? <IconCheck /> : null}
                        </button>
                      )
                    })}
                  </div>
                ))}
                {!flat.length ? <p className="ui-menu-none">Nothing matches “{find}”.</p> : null}
              </div>
            </div>,
            (box.current?.closest('.lv') as HTMLElement | null) ?? document.body,
          )
        : null}
    </div>
  )
}

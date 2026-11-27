/**
 * The Library's shelves, shared by everything and by each series kit: a titled row, a grid
 * that is one full row wide, its loading boxes, and the one quiet line an empty shelf shows.
 */
import { useEffect, useState, type ReactNode } from 'react'

import { Skeleton } from '../../ui/Img'

/* ------------------------------------------------------------------ layout */

/** Cards a row holds at this width, so a shelf is one full row. Kept in step with the CSS. */
export function useCols(): number {
  const pick = () =>
    matchMedia('(max-width: 640px)').matches
      ? 2
      : matchMedia('(max-width: 1000px)').matches
        ? 3
        : matchMedia('(max-width: 1280px)').matches
          ? 4
          : 6
  const [n, setN] = useState(pick)
  useEffect(() => {
    const again = () => setN(pick())
    addEventListener('resize', again)
    return () => removeEventListener('resize', again)
  }, [])
  return n
}

export function Shelf({
  title,
  note,
  more,
  act,
  children,
}: {
  title: string
  note?: string
  more?: () => void
  act?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="lx-shelf" aria-label={title}>
      <div className="lx-sh">
        <h2>{title}</h2>
        {note ? <small>{note}</small> : null}
        <span className="lx-sp" />
        {act}
        {more ? (
          <button type="button" className="lx-more" onClick={more}>
            See all
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="M5 12h14M13 6l6 6-6 6" />
            </svg>
          </button>
        ) : null}
      </div>
      {children}
    </section>
  )
}

export const Grid = ({ children }: { children: ReactNode }) => (
  <div className="lx-grid">{children}</div>
)

export function Loading({ cols, wide }: { cols: number; wide?: boolean }) {
  return (
    <div className="lx-grid">
      {Array.from({ length: cols }, (_, i) => (
        <Skeleton key={i} className={`lx-skel${wide ? ' wide' : ''}`} />
      ))}
    </div>
  )
}

/** An empty shelf is one quiet line and its one action, never a row of empty boxes. */
export function Invite({
  title,
  line,
  act,
  onAct,
}: {
  title: string
  line: string
  act?: string
  onAct?: () => void
}) {
  return (
    <div className="lx-invite">
      <span>
        <b>{title}</b>
        <small>{line}</small>
      </span>
      {act && onAct ? (
        <button type="button" className="ui-chip" onClick={onAct}>
          {act}
        </button>
      ) : null}
    </div>
  )
}

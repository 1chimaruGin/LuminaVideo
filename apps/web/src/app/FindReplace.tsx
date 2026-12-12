/**
 * Find and replace across every line — a name the speech engine got wrong is usually wrong in
 * thirty places. Shared by the editor and the Words page, which list the same lines.
 *
 * Matched against the words that will be burnt in, replaced literally. Each change is one
 * request (`POST /projects/{id}/lines`), so it lands everywhere or nowhere, and each can be
 * undone — the last first — putting back exactly what those lines said before.
 *
 * The matches can be walked one at a time, ↑ ↓ or Enter / Shift+Enter, and replaced one at a
 * time: the same word is often wrong in most lines and right in a few, and Replace all cannot
 * tell those apart. The page is told which line the current match is in, so it can bring
 * that line into view — and the editor, the video to it.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { messageOf } from '../api/errors'

/** A line to search: its scene's id, and the words that will be burnt in. */
export type FindLine = { id: string; text: string }
export type LineEdit = { scene_id: string; text: string }

/** One occurrence: in which line, and where in its text. */
type Match = { line: FindLine; start: number; end: number }

//: How much of the line to show either side of the match being looked at.
const AROUND = 18

export function useFindReplace(
  lines: FindLine[],
  apply: (edits: LineEdit[]) => Promise<unknown>,
  {
    onGo,
    active = null,
  }: {
    onGo?: (lineId: string) => void
    /** The line the page is on — chosen, or playing. A match in it becomes the current one, so
     *  Replace changes the word in the line in front of the creator, not one they left. */
    active?: string | null
  } = {},
): { matches: ReadonlySet<string>; current: string | null; ui: ReactNode } {
  const [find, setFind] = useState('')
  const [swap, setSwap] = useState('')
  const [matchCase, setMatchCase] = useState(false)
  //: Which match is current, as an index into `found`.
  const [at, setAt] = useState(0)
  //: What each change undoes, newest last.
  const [history, setHistory] = useState<{ count: number; lines: number; undo: LineEdit[] }[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const pattern = useMemo(
    () => (find ? find.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') : null),
    [find],
  )
  const flags = matchCase ? 'g' : 'gi'
  //: Every occurrence, in the order the lines are listed.
  const found = useMemo(() => {
    const out: Match[] = []
    if (!pattern) return out
    for (const line of lines) {
      for (const m of line.text.matchAll(new RegExp(pattern, flags))) {
        out.push({ line, start: m.index ?? 0, end: (m.index ?? 0) + m[0].length })
      }
    }
    return out
  }, [pattern, flags, lines])
  const matches = useMemo(() => new Set(found.map((m) => m.line.id)), [found])
  const lineCount = matches.size
  //: Kept in range as matches come and go — a replace removes one, an edit may add one.
  const index = found.length ? Math.min(at, found.length - 1) : 0
  const current = found[index] ?? null

  //: The first match in the active line, if it has one.
  const firstIn = (id: string | null) => (id ? found.findIndex((m) => m.line.id === id) : -1)
  //: A new search starts in the active line, or else at its first match.
  useEffect(() => setAt(Math.max(0, firstIn(active))), [pattern, flags]) // eslint-disable-line react-hooks/exhaustive-deps
  //: Moving to another line moves the current match into it. Not while it is already there:
  //: walking the matches of one line with ↓ keeps the one it is on.
  useEffect(() => {
    if (!active || current?.line.id === active) return
    const i = firstIn(active)
    if (i >= 0) setAt(i)
  }, [active]) // eslint-disable-line react-hooks/exhaustive-deps

  const go = (to: number) => {
    if (!found.length) return
    const next = (to + found.length) % found.length
    setAt(next)
    onGo?.(found[next]!.line.id)
  }

  const save = async (edits: LineEdit[], undo: LineEdit[], count: number) => {
    setBusy(true)
    setError(null)
    try {
      await apply(edits)
      setHistory((h) => [...h, { count, lines: edits.length, undo }])
      return true
    } catch (e) {
      setError(messageOf(e, 'That did not save.'))
      return false
    } finally {
      setBusy(false)
    }
  }

  //: Just the current occurrence — the rest of its line is left as it is.
  const replaceOne = async () => {
    if (!current) return
    const { line, start, end } = current
    const text = line.text.slice(0, start) + swap + line.text.slice(end)
    if (await save([{ scene_id: line.id, text }], [{ scene_id: line.id, text: line.text }], 1)) {
      //: On to the next match. Once this one is gone the next sits at the same index — unless
      //: the replacement still matches ("left" → "LEFT" without match case), which would stop
      //: on it forever, so then it is one further on.
      const stays = new RegExp(pattern ?? '', matchCase ? '' : 'i').test(swap)
      const remaining = found.length - (stays ? 0 : 1)
      if (remaining > 0) {
        setAt((stays ? index + 1 : index) % remaining)
        const following = found[index + 1] ?? found[0]
        if (following && following !== current) onGo?.(following.line.id)
      }
    }
  }

  const replaceAll = async () => {
    if (!pattern || !found.length) return
    const re = new RegExp(pattern, flags)
    const before = lines.filter((line) => matches.has(line.id))
    await save(
      //: A function, so `$1` or `$&` in the replacement is text rather than a pattern.
      before.map((line) => ({ scene_id: line.id, text: line.text.replace(re, () => swap) })),
      before.map((line) => ({ scene_id: line.id, text: line.text })),
      found.length,
    )
  }

  const undo = async () => {
    const last = history.at(-1)
    if (!last) return
    setBusy(true)
    try {
      await apply(last.undo)
      setHistory((h) => h.slice(0, -1))
    } catch (e) {
      setError(messageOf(e, 'That did not save.'))
    } finally {
      setBusy(false)
    }
  }
  const last = history.at(-1)

  const ui = (
    <div className="ed-find" role="search">
      <input
        type="text"
        placeholder="Find"
        value={find}
        onChange={(e) => {
          setFind(e.target.value)
          setHistory([])
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') go(e.shiftKey ? index - 1 : current ? index + 1 : 0)
        }}
        aria-label="Find"
      />
      <span className="ed-find-arrow">→</span>
      <input
        type="text"
        placeholder="Replace with"
        value={swap}
        onChange={(e) => setSwap(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') void replaceOne()
        }}
        aria-label="Replace with"
      />
      <button
        type="button"
        className="ed-find-case"
        aria-pressed={matchCase}
        onClick={() => setMatchCase((v) => !v)}
        title="Match upper and lower case exactly"
      >
        Aa
      </button>
      <span className="ed-find-nav" role="group" aria-label="Go through the matches">
        <button
          type="button"
          disabled={!found.length}
          onClick={() => go(index - 1)}
          aria-label="Previous match"
          title="Previous · Shift+Enter"
        >
          ↑
        </button>
        <button
          type="button"
          disabled={!found.length}
          onClick={() => go(index + 1)}
          aria-label="Next match"
          title="Next · Enter"
        >
          ↓
        </button>
      </span>
      <small className="ed-find-count" title={found.length ? `${found.length} in ${lineCount} lines` : undefined}>
        {find ? (found.length ? `${index + 1} / ${found.length}` : 'No matches') : ''}
      </small>
      <button
        type="button"
        className="ed-find-one"
        disabled={!current || busy}
        onClick={() => void replaceOne()}
        title="Replace this one and go to the next · Enter in Replace with"
      >
        Replace
      </button>
      <button
        type="button"
        className="ed-find-go"
        disabled={!found.length || busy}
        onClick={() => void replaceAll()}
        title={`Replace in every line: ${found.length} in ${lineCount} ${lineCount === 1 ? 'line' : 'lines'}`}
      >
        Replace all
      </button>
      {/* The match Replace changes, in its words: a line can have the same word twice, and the
          line being marked does not say which of them is meant. */}
      {current ? (
        <p className="ed-find-where" aria-live="polite">
          <span className="ed-find-where-n">Line {lines.indexOf(current.line) + 1}</span>
          <span className="ed-find-where-text">
            {current.start > AROUND ? '…' : ''}
            {current.line.text.slice(Math.max(0, current.start - AROUND), current.start)}
            <mark>{current.line.text.slice(current.start, current.end)}</mark>
            {current.line.text.slice(current.end, current.end + AROUND)}
            {current.end + AROUND < current.line.text.length ? '…' : ''}
          </span>
        </p>
      ) : null}
      {last ? (
        <span className="ed-find-done">
          Replaced {last.count} in {last.lines} {last.lines === 1 ? 'line' : 'lines'}
          <button type="button" disabled={busy} onClick={() => void undo()}>
            Undo
          </button>
        </span>
      ) : null}
      {error ? <small className="ed-find-error">{error}</small> : null}
    </div>
  )

  return { matches, current: current?.line.id ?? null, ui }
}

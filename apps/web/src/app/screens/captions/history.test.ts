import { describe, expect, it } from 'vitest'

import { HISTORY_LIMIT, emptyHistory, forgotten, recorded, redone, undone } from './history'

type S = { at: number }

describe('the editor history', () => {
  it('keeps the newest steps, up to the limit', () => {
    let h = emptyHistory<S>()
    for (let i = 0; i < HISTORY_LIMIT + 5; i++) h = recorded(h, { at: i })
    expect(h.undos).toHaveLength(HISTORY_LIMIT)
    expect(h.undos[0]).toEqual({ at: 5 })
    expect(h.undos.at(-1)).toEqual({ at: HISTORY_LIMIT + 4 })
  })

  it('undo hands the present to redo, and redo hands it back', () => {
    const before = { at: 1 }
    let h = recorded(emptyHistory<S>(), before)
    h = undone(h, { at: 2 })
    expect(h).toEqual({ undos: [], redos: [{ at: 2 }] })
    h = redone(h, { at: 1 })
    expect(h).toEqual({ undos: [{ at: 1 }], redos: [] })
  })

  it('a new edit ends the run redo could walk back through', () => {
    let h = recorded(emptyHistory<S>(), { at: 1 })
    h = undone(h, { at: 2 })
    h = recorded(h, { at: 3 })
    expect(h.redos).toEqual([])
  })

  it('a step that could not be put back is dropped, not handed over', () => {
    const h = undone(recorded(emptyHistory<S>(), { at: 1 }), null)
    expect(h).toEqual({ undos: [], redos: [] })
  })

  it('a refused save takes only its own step back out', () => {
    const kept = { at: 1 }
    const refused = { at: 1 }
    const h = forgotten(recorded(recorded(emptyHistory<S>(), kept), refused), refused)
    expect(h.undos).toHaveLength(1)
    expect(h.undos[0]).toBe(kept)
  })
})

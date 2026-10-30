/**
 * The playhead store: what the editor's every-frame clock rests on. A listener told about a move
 * that did not happen re-renders for nothing; one not told about a real move leaves the
 * playhead behind — so both directions are pinned.
 */
import { describe, expect, it, vi } from 'vitest'

import { playhead } from './playhead'

describe('the playhead', () => {
  it('starts at zero and keeps where it is set', () => {
    const head = playhead()
    expect(head.get()).toBe(0)
    head.set(1500)
    expect(head.get()).toBe(1500)
  })

  it('tells its listeners when it moves, and only then', () => {
    const head = playhead()
    const heard = vi.fn()
    head.subscribe(heard)
    head.set(40)
    head.set(40)
    head.set(80)
    expect(heard).toHaveBeenCalledTimes(2)
  })

  it('stops telling a listener that has gone', () => {
    const head = playhead()
    const heard = vi.fn()
    const leave = head.subscribe(heard)
    leave()
    head.set(100)
    expect(heard).not.toHaveBeenCalled()
  })

  it('keeps each editor its own', () => {
    const one = playhead()
    const two = playhead()
    one.set(500)
    expect(two.get()).toBe(0)
  })
})

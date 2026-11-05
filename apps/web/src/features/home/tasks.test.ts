import { describe, expect, it } from 'vitest'

import type { Studio } from '../../app/live'
import { startTask } from './tasks'

/** Just what the Series task touches: where it goes, and what it hands over. */
function studio() {
  const done: { seed: unknown; page: string | null } = { seed: undefined, page: null }
  const s = {
    setSeed: (x: unknown) => (done.seed = x),
    go: (page: string) => (done.page = page),
  } as unknown as Studio
  return { s, done }
}

describe('the Series task on Home', () => {
  it('opens the shows, like the Series tab, when nothing was typed', () => {
    const { s, done } = studio()
    startTask(s, 'series')
    expect(done).toEqual({ seed: null, page: 'series' })
    startTask(s, 'series', { file: null, text: '   ' })
    expect(done.seed).toBeNull()
  })

  it('starts a new episode with the topic typed on Home', () => {
    const { s, done } = studio()
    startTask(s, 'series', { file: null, text: ' The first Monday ' })
    expect(done).toEqual({ seed: { file: null, text: 'The first Monday' }, page: 'series' })
  })
})

/**
 * The API's rows as the screens draw them. A finished scene shows its final picture, a failed
 * one says why, and a stage is done only when nothing is still working on it.
 */
import type { RenderOut, SceneOut } from '@lumina/client'
import { describe, expect, it, vi } from 'vitest'

import { beatsOf, formatsOf, progressOf, toScene } from './rows'

//: The real one reads the page's address to find the API; these only need a stable URL.
vi.mock('../api/client', () => ({ assetUrl: (id: string) => `/assets/${id}` }))

function row(over: Partial<SceneOut> = {}): SceneOut {
  return {
    id: 's1',
    index: 0,
    prompt: '',
    script_line: 'A line.',
    caption: 'A line.',
    duration_ms: 2500,
    source_start_ms: 1000,
    tier: 'stock',
    state: 'preview',
    error: null,
    preview_asset_id: 'p1',
    final_asset_id: null,
    vo_asset_id: null,
    ...over,
  }
}

function render(over: Partial<RenderOut>): RenderOut {
  return { id: 'r', aspect: '9:16', status: 'ready', asset_id: null, ...over }
}

describe('a scene', () => {
  it('shows its final picture once it has one, never the preview over it', () => {
    expect(toScene(row(), false).media).toBe('url("/assets/p1")')
    const done = toScene(row({ state: 'final', final_asset_id: 'f1' }), true)
    expect(done.media).toBe('url("/assets/f1")')
    expect(done.status).toBe('final')
    expect(done.selected).toBe(true)
  })

  it('is working while it is drawn or upgraded, and says why it failed', () => {
    expect(toScene(row({ state: 'previewing' }), false).busy).toBe(true)
    expect(toScene(row({ state: 'upgrading' }), false).busy).toBe(true)
    const failed = toScene(row({ state: 'failed', error: 'No picture.' }), false)
    expect([failed.failed, failed.error, failed.busy]).toEqual([true, 'No picture.', false])
  })

  it('has no still when its first picture is a clip', () => {
    expect(toScene(row({ picture_is_clip: true }), false).stillUrl).toBeNull()
    expect(toScene(row(), false).stillUrl).toBe('/assets/p1')
  })

  it('is timed in seconds, and waits on a plate before its picture lands', () => {
    const waiting = toScene(row({ preview_asset_id: null }), false)
    expect(waiting.time).toBe('2.5s')
    expect(waiting.loaded).toBe(false)
    expect(waiting.media).toMatch(/^linear-gradient/)
  })
})

describe('script beats', () => {
  const lines = (n: number) => beatsOf(Array.from({ length: n }, (_, i) => row({ id: `s${i}` })))

  it('opens on the hook and ends on the call to action', () => {
    expect(lines(5).map((b) => b.kind)).toEqual(['hook', 'setup', 'turn', 'payoff', 'cta'])
  })

  it('has no setup, payoff or call to action in a script too short for them', () => {
    expect(lines(1).map((b) => b.kind)).toEqual(['hook'])
    expect(lines(3).map((b) => b.kind)).toEqual(['hook', 'turn', 'cta'])
  })
})

describe('progress', () => {
  const scenes = [toScene(row(), false)]

  it('has heard and planned by the time there are lines', () => {
    const now = progressOf(scenes, [], false)
    expect([now.ingest, now.transcribe, now.plan]).toEqual(['done', 'done', 'done'])
    expect(progressOf([], [], false).plan).toBe('todo')
  })

  it('is still exporting while any shape is, though another is ready', () => {
    const renders = [render({ status: 'ready' }), render({ aspect: '16:9', status: 'running' })]
    expect(progressOf(scenes, renders, false).compose).toBe('now')
  })

  it('has checked the words once the creator did, with no export yet', () => {
    expect(progressOf(scenes, [], true).captions).toBe('done')
    expect(progressOf(scenes, [], false).captions).toBe('todo')
  })
})

describe('each shape', () => {
  it('is idle until asked for, and reads the newest export of it', () => {
    const shapes = formatsOf([
      render({ status: 'running' }),
      render({ status: 'ready' }),
      render({ aspect: '16:9', status: 'ready', stale: true }),
      render({ aspect: '1:1', status: 'failed' }),
    ])
    expect(shapes['9:16']).toBe('working')
    expect(shapes['16:9']).toBe('stale')
    expect(shapes['1:1']).toBe('failed')
    expect(shapes.original).toBe('idle')
  })
})

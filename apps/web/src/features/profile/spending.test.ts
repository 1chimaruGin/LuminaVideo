import { describe as group, expect, it } from 'vitest'

import type { LedgerEntryOut } from '@lumina/client'

import { byDay, describe, signed } from './spending'

const at = (iso: string, rest: Partial<LedgerEntryOut>): LedgerEntryOut => ({
  id: Math.random().toString(36),
  kind: 'reserve',
  amount: 5,
  reason: null,
  created_at: iso,
  step: null,
  about: null,
  ...rest,
})

group('the credit history in words', () => {
  it('names the step and the video a charge was for', () => {
    const d = describe(
      at('2026-11-06T18:16:00', { amount: 60, step: 'series.board', about: 'The Afternoon Slump' }),
    )
    expect(d).toEqual({ what: 'Storyboard', about: 'The Afternoon Slump', delta: -60 })
  })

  it('says what a refund gave back and why', () => {
    const d = describe(
      at('2026-11-07T00:29:00', {
        kind: 'refund',
        reason: 'job_failed',
        step: 'series.write',
        about: 'Next Life',
      }),
    )
    expect(d).toEqual({ what: 'Script · refunded', about: 'Next Life · did not finish', delta: 5 })
  })

  it('reads an old hold by its reason, and never says "Making a video"', () => {
    expect(describe(at('2026-11-01T10:00:00', { reason: 'speech' }))?.what).toBe('Voice')
    expect(describe(at('2026-11-01T10:00:00', {}))?.what).toBe('Work in the Studio')
  })

  it('hides a commit: the hold it settles is already a row', () => {
    expect(describe(at('2026-11-01T10:00:00', { kind: 'commit' }))).toBeNull()
  })

  it('groups by day, newest first, with the day total', () => {
    const now = new Date('2026-11-07T12:00:00')
    const days = byDay(
      [
        at('2026-11-07T00:44:00', { amount: 5, step: 'series.write' }),
        at('2026-11-07T00:29:00', { kind: 'refund', amount: 5, reason: 'job_failed' }),
        at('2026-11-07T00:20:00', { amount: 5 }),
        at('2026-11-06T18:21:00', { kind: 'commit', amount: 20 }),
        at('2026-11-06T18:21:00', { amount: 20, step: 'episode' }),
      ],
      now,
    )
    expect(days.map((d) => [d.label, d.total, d.rows.length])).toEqual([
      ['Today', -5, 3],
      ['Yesterday', -20, 1],
    ])
  })

  it('signs with a real minus', () => {
    expect([signed(-1200), signed(5), signed(0)]).toEqual(['−1,200', '+5', '0'])
  })
})

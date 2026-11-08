import { describe, expect, it } from 'vitest'

import type { EpisodeOut, ProjectOut, SplitSummaryOut } from '@lumina/client'

import { byDay, itemsOf, mondayOf, needOf, stateOf, weekLabel } from './week'

const project = (id: string, recipe: string, created: string, edited?: string): ProjectOut =>
  ({
    id,
    title: id,
    recipe,
    language: 'en',
    current_plan_id: null,
    created_at: created,
    edited_at: edited ?? null,
  }) as ProjectOut

// Thursday 5 Nov 2026, noon local time.
const now = new Date(2026, 10, 5, 12)

describe('mondayOf', () => {
  it('is the Monday of the same week, at midnight', () => {
    expect(mondayOf(now)).toEqual(new Date(2026, 10, 2))
  })
  it('counts Sunday as the end of the week, not the start', () => {
    expect(mondayOf(new Date(2026, 10, 8, 23))).toEqual(new Date(2026, 10, 2))
  })
})

describe('byDay', () => {
  const day = (d: number, h = 12) => new Date(2026, 10, d, h).toISOString()
  it('puts each video in the column of the day it was last worked on, newest first', () => {
    const items = itemsOf([
      project('mon', 'dub', day(2)),
      project('late', 'dub', day(1), day(4, 9)),
      project('wed', 'subtitle_only', day(4, 18)),
    ])
    expect(byDay(items, now).map((d) => d.map((x) => x.id))).toEqual([
      ['mon'],
      [],
      ['wed', 'late'],
      [],
      [],
      [],
      [],
    ])
  })
  it('leaves out videos last worked on before this week', () => {
    expect(byDay(itemsOf([project('old', 'dub', day(1))]), now).flat()).toEqual([])
  })
})

describe('stateOf', () => {
  it('says where an episode or a split has got in a word or two', () => {
    const at = day0()
    const [ep, sp] = itemsOf(
      [],
      [
        {
          id: 'e',
          title: 'x',
          topic: '',
          state: 'script',
          problem: null,
          created_at: at,
          updated_at: at,
        } as EpisodeOut,
      ],
      [{ id: 's', title: 'y', state: 'done', updated_at: at } as SplitSummaryOut],
    )
    expect([stateOf(ep!), stateOf(sp!)]).toEqual(['Check script', 'Cut'])
    //: On the card, only what asks for the creator: the check, not the finished split.
    expect([needOf(ep!), needOf(sp!)]).toEqual(['Check script', null])
  })
})

const day0 = () => new Date(2026, 10, 4).toISOString()

describe('itemsOf', () => {
  it('puts explainers, old and new, in one lane, a story in Story whether in a series or not, and splits in theirs', () => {
    const at = new Date(2026, 10, 4).toISOString()
    const items = itemsOf(
      [project('old', 'explainer', at), project('dub', 'dub', at)],
      [
        {
          id: 'ep',
          show_id: null,
          format: 'survive',
          title: '',
          topic: 'Lost in the Sahara',
          created_at: at,
          updated_at: at,
        } as EpisodeOut,
        {
          id: 'ep2',
          show_id: 'show',
          format: 'story',
          title: 'The First Boss',
          topic: '',
          created_at: at,
          updated_at: at,
        } as EpisodeOut,
      ],
      [{ id: 'sp', title: 'night_market', updated_at: at } as SplitSummaryOut],
    )
    expect(items.map((x) => [x.lane, x.title])).toEqual([
      ['explainer', 'old'],
      ['dub', 'dub'],
      ['explainer', 'Lost in the Sahara'],
      ['story', 'The First Boss'],
      ['split', 'night market'],
    ])
  })
})

describe('weekLabel', () => {
  it('names the week', () => {
    expect(weekLabel(now)).toBe('2 – 8 Nov')
    expect(weekLabel(new Date(2026, 9, 29))).toBe('26 Oct – 1 Nov')
  })
})

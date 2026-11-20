import { describe, expect, it } from 'vitest'

import { type Cue, markEdge, placedOf, stepEdit, withMarks } from './model'

//: As the screen test's edit: 3–6 s cut out of one upload, then a second upload joined on.
const edit = placedOf([
  { id: 'before', asset_id: 'one', in_ms: 0, out_ms: 3000 },
  { id: 'after', asset_id: 'one', in_ms: 6000, out_ms: 12_000 },
  { id: 'joined', asset_id: 'two', in_ms: 500, out_ms: 4500 },
])

describe('playing an edited video', () => {
  it('maps the upload’s time to the finished video’s', () => {
    expect(stepEdit(edit, 0, 1500)).toEqual({ kind: 'at', ms: 1500 })
    expect(stepEdit(edit, 1, 7000)).toEqual({ kind: 'at', ms: 4000 })
  })

  it('at a cut in the same upload, seeks over it', () => {
    expect(stepEdit(edit, 0, 2995)).toEqual({ kind: 'next', index: 1, src: 6000, at: 3000, sameUpload: true })
  })

  it('at the end of a clip of another upload, switches to it', () => {
    expect(stepEdit(edit, 1, 12_000)).toEqual({ kind: 'next', index: 2, src: 500, at: 9000, sameUpload: false })
  })

  it('at the end of the last clip, stops', () => {
    expect(stepEdit(edit, 2, 4495)).toEqual({ kind: 'end' })
  })

  it('a seek that landed well before its clip is put back at the clip’s start', () => {
    expect(stepEdit(edit, 1, 5000)).toEqual({ kind: 'back', src: 6000 })
    //: A little early is left alone: seeks land a few frames short.
    expect(stepEdit(edit, 1, 5900)).toEqual({ kind: 'at', ms: 3000 })
  })
})

describe('marking a line with [ and ]', () => {
  const cue = (id: string, startMs: number, endMs: number) => ({ id, startMs, endMs }) as unknown as Cue
  //: As the screen test's subtitle file: lines at 1–3 s, 4–6 s and 7–9 s.
  const cues = [cue('a', 1000, 3000), cue('b', 4000, 6000), cue('c', 7000, 9000)]

  it('] ends the line on screen here', () => {
    expect(markEdge(cues, cues[1]!, 5000, ']', 12_000)).toEqual({ id: 'b', startMs: 4000, durationMs: 1000 })
  })

  it('[ in a gap starts the line coming up', () => {
    expect(markEdge(cues, null, 3500, '[', 12_000)).toEqual({ id: 'b', startMs: 3500, durationMs: 2500 })
  })

  it('is kept off the lines either side', () => {
    expect(markEdge(cues, cues[1]!, 2000, '[', 12_000)?.startMs).toBe(3000)
    expect(markEdge(cues, cues[1]!, 8000, ']', 12_000)).toMatchObject({ durationMs: 3000 })
  })

  it('leaves a line at least 200 ms long', () => {
    expect(markEdge(cues, cues[1]!, 5950, '[', 12_000)?.startMs).toBe(5800)
    expect(markEdge(cues, cues[1]!, 4050, ']', 12_000)?.durationMs).toBe(200)
  })

  it('after the last line, there is nothing to mark', () => {
    expect(markEdge(cues, null, 10_000, '[', 12_000)).toBeNull()
  })

  it('] then [ before the first is saved keeps both', () => {
    const end = markEdge(cues, cues[1]!, 5000, ']', 12_000)!
    const marked = new Map([[end.id, { startMs: end.startMs, endMs: end.startMs + end.durationMs }]])
    //: The plan has not come back: `cues` still ends the line at 6 s.
    expect(markEdge(withMarks(cues, marked), null, 3000, '[', 12_000)).toEqual({
      id: 'b',
      startMs: 3000,
      durationMs: 2000,
    })
  })
})

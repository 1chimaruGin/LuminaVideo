import { describe, expect, it } from 'vitest'

import { controlsFor, startingFraming } from './framing'
import { FITTED, type Framing, fillZoom } from './model'

//: A 16:9 picture in a 9:16 frame, as the screen test frames it.
const filled = fillZoom(16 / 9, 9 / 16)

/** The framing each control asks for. */
const asked = (frame: Framing, press: (c: ReturnType<typeof controlsFor>) => void) => {
  let got: Framing | null = null
  press(controlsFor(frame, filled, (next) => (got = next)))
  return got
}

describe('where a shape starts', () => {
  it('fitted, when it has never been framed', () => {
    expect(startingFraming(undefined, false, filled)).toEqual(FITTED)
  })

  it('filled, for a narration never framed — as the export does', () => {
    expect(startingFraming(undefined, true, filled).zoom).toBe(filled)
  })

  it('as saved, once it has been', () => {
    expect(startingFraming({ zoom: 2, y: 0.7 }, true, filled)).toEqual({ ...FITTED, zoom: 2, y: 0.7 })
  })
})

describe('the Background panel', () => {
  const moved: Framing = { ...FITTED, x: 0.2, y: 0.8, zoom: 2 }

  it('Fit and Fill put the picture back in the middle', () => {
    expect(asked(moved, (c) => c.onFit())).toEqual({ ...moved, zoom: 1, x: 0.5, y: 0.5 })
    expect(asked(moved, (c) => c.onFill())).toEqual({ ...moved, zoom: filled, x: 0.5, y: 0.5 })
  })

  it('lights Fit at zoom 1 and Fill at the fill, and neither between', () => {
    expect(controlsFor(FITTED, filled, () => {})).toMatchObject({ fit: true, fill: false, covered: false })
    expect(controlsFor({ ...FITTED, zoom: filled }, filled, () => {})).toMatchObject({ fit: false, fill: true, covered: true })
    expect(controlsFor({ ...FITTED, zoom: 2 }, filled, () => {})).toMatchObject({ fit: false, fill: false, covered: false })
  })

  it('choosing a background leaves the zoom and the place alone', () => {
    expect(asked(moved, (c) => c.onBackground('blur'))).toEqual({ ...moved, background: 'blur' })
  })

  it('a project saved with black shows, and keeps, the colour black', () => {
    const black: Framing = { ...FITTED, background: 'black', color: '#ff0000' }
    expect(controlsFor(black, filled, () => {})).toMatchObject({ background: 'color', colour: '#000000' })
    expect(asked(black, (c) => c.onBackground('color'))).toMatchObject({ background: 'color', color: '#000000' })
  })
})

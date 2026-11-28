import { describe, expect, it } from 'vitest'

import type { ProjectOut } from '@lumina/client'

import { usedImages } from './images'

const A = '0f5c2a8e-4b1d-4c3e-9a77-1d2e3f405162'
const B = '1a2b3c4d-4b1d-4c3e-9a77-1d2e3f405162'

const project = (id: string, at: string, framing: Record<string, Record<string, unknown>>, title = id) =>
  ({ id, title, created_at: at, framing }) as unknown as ProjectOut

describe('the images a creator has used', () => {
  it('gathers backgrounds and side panels from every shape, each image once, newest first', () => {
    const images = usedImages([
      project('ep7', '2026-11-20T10:00:00Z', { '9:16': { background_image: A, top_image: B } }),
      project('ep8', '2026-11-27T10:00:00Z', { '9:16': { background_image: A }, '16:9': { bottom_image: A } }),
    ])
    expect(images.map((i) => i.asset)).toEqual([A, B])
    expect(images[0]!.projects.map((p) => p.id)).toEqual(['ep8', 'ep7'])
    expect(images[0]!.at).toBe('2026-11-27T10:00:00Z')
    expect(images[1]!.projects.map((p) => p.id)).toEqual(['ep7'])
  })

  it('has nothing for projects with no images, and names an untitled one', () => {
    expect(usedImages([project('a', '2026-11-20T10:00:00Z', { '9:16': { background: 'blur' } })])).toEqual([])
    const [only] = usedImages([project('b', '2026-11-20T10:00:00Z', { '9:16': { top_image: A } }, '')])
    expect(only!.projects[0]!.title).toBe('Untitled')
  })
})

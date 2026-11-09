import { describe, expect, it } from 'vitest'

import type { ProjectOut } from '@lumina/client'

import { laneOfProject } from '../../app/steps'
import { lengthOf, preparing, progressOf, stateOf } from './progress'

const project = (extra: Partial<ProjectOut> = {}): ProjectOut =>
  ({
    id: 'p',
    title: 'Night market',
    recipe: 'dub',
    language: 'my',
    current_plan_id: null,
    created_at: '2026-11-02T00:00:00Z',
    ...extra,
  }) as ProjectOut

const phase = (
  status: 'running' | 'ready' | 'failed',
  states: ('done' | 'now' | 'todo' | 'failed')[],
) => ({
  prepare: { status, steps: states.map((state, k) => ({ stage: `s${k}`, state })) },
})

describe('stateOf', () => {
  it('says exported first, whatever else is true', () => {
    expect(
      stateOf(
        project({
          exported: ['tiktok'],
          phases: phase('running', ['now']) as ProjectOut['phases'],
        }),
      ),
    ).toBe('exported')
  })
  it('tells preparing, failed, in progress and draft apart', () => {
    expect(
      stateOf(project({ phases: phase('running', ['done', 'now']) as ProjectOut['phases'] })),
    ).toBe('preparing')
    expect(
      stateOf(project({ phases: phase('failed', ['done', 'failed']) as ProjectOut['phases'] })),
    ).toBe('failed')
    expect(stateOf(project({ current_plan_id: 'plan' }))).toBe('working')
    expect(stateOf(project())).toBe('draft')
  })
})

describe('progressOf', () => {
  it('uses the task’s own steps', () => {
    expect(progressOf(project(), -1).steps).toEqual(['Words', 'Voice', 'Edit', 'Export'])
  })
  it('counts every step done once exported', () => {
    expect(progressOf(project({ exported: ['tiktok'] }), 1).at).toBe(4)
  })
  it('takes the step reached in this browser, else one step done once there is a plan', () => {
    expect(progressOf(project({ current_plan_id: 'plan' }), 2).at).toBe(2)
    expect(progressOf(project({ current_plan_id: 'plan' }), -1).at).toBe(1)
    expect(progressOf(project(), -1).at).toBe(0)
  })
  it('never points past the last step', () => {
    expect(progressOf(project(), 9).at).toBe(3)
  })
})

describe('preparing and lengthOf', () => {
  it('counts the server’s preparation steps while it runs', () => {
    expect(
      preparing(
        project({
          phases: phase('running', ['done', 'done', 'now', 'todo']) as ProjectOut['phases'],
        }),
      ),
    ).toEqual({ done: 2, of: 4 })
    expect(
      preparing(project({ phases: phase('ready', ['done']) as ProjectOut['phases'] })),
    ).toBeNull()
  })
  it('writes a length as people read it', () => {
    expect(lengthOf(185_000)).toBe('3:05')
    expect(lengthOf(3_730_000)).toBe('1:02:10')
    expect(lengthOf(null)).toBe('')
  })
})

describe('a one-clip video', () => {
  const avatar = (extra: Partial<ProjectOut> = {}) =>
    project({
      recipe: 'explainer',
      tool: 'talking_avatar',
      clip: 'avatar',
      current_plan_id: 'x',
      ...extra,
    })

  it('is listed under its own lane, not the explainer it was planned as', () => {
    expect(laneOfProject(avatar())).toBe('avatar')
    expect(laneOfProject(project())).toBe('dub')
  })

  it('is finished when its clip has landed, with no export to wait for', () => {
    expect(stateOf(avatar())).toBe('working')
    expect(stateOf(avatar({ clip_asset_id: 'a' }))).toBe('exported')
    expect(progressOf(avatar({ clip_asset_id: 'a' }), -1)).toEqual({
      steps: ['Photo', 'Made'],
      at: 2,
    })
  })
})

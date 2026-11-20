/**
 * A project opened again while it is still being made says its own languages — what was
 * spoken and what it comes out as — not the form's defaults, which start over at English.
 */
import { readFileSync } from 'node:fs'

import { expect, request, test } from '@playwright/test'

import { API, CLIP, signUp } from './helpers'

test('a video reopened while it is made says its own languages, top and middle', async ({ page }) => {
  const { token } = await signUp(page)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const up = await ctx.post('/uploads', {
    multipart: { file: { name: '拦婚赴安.mp4', mimeType: 'video/mp4', buffer: readFileSync(CLIP) } },
  })
  expect(up.status(), await up.text()).toBe(201)
  //: Chinese into Burmese, from a video with no subtitle file: it is listened to.
  const made = await ctx.post('/projects', {
    data: {
      brief: '拦婚赴安',
      recipe: 'subtitle_only',
      language: 'my',
      source_language: 'zh',
      source_asset_id: ((await up.json()) as { asset_id: string }).asset_id,
    },
  })
  expect(made.status(), await made.text()).toBe(202)
  const id = ((await made.json()) as { id: string }).id

  //: Still being listened to, as a long Chinese upload is for minutes: its preparing still
  //: running, and no plan yet. The screen tests have no engine to take that long, and the
  //: project would otherwise be finished — its title spread over the clip — before the page.
  await page.route(new RegExp(`/projects/${id}(\\?.*)?$`), async (route) => {
    const real = await route.fetch()
    const project = (await real.json()) as { phases?: { prepare?: { status?: string } } }
    if (project.phases?.prepare) project.phases.prepare.status = 'running'
    await route.fulfill({ response: real, json: project })
  })
  await page.route(new RegExp(`/projects/${id}/plan(\\?.*)?$`), (route) =>
    route.fulfill({ status: 404, json: { detail: 'no plan yet' } }),
  )

  //: Opened again in a new tab, so the form behind the page is at its defaults — and the
  //: list of videos, read at sign-up before this one existed, is read again.
  await page.goto(`/#/p/${id}/recipe`)
  await page.reload()
  await expect(page.getByText('Subtitle · Chinese → Burmese')).toBeVisible()
  await expect(page.getByText('Translating to Burmese')).toBeVisible()
  await expect(page.getByText('Translating to English')).toHaveCount(0)
  await ctx.dispose()
})

/**
 * The inspector's Captions and Audio panels: every line shifted at once, the captions made
 * bigger and kept that way after a reload, and the video's own sound offered with its volume.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

type Scene = { index: number; source_start_ms: number | null; duration_ms: number }

test('Shift all moves every line, a bigger caption is kept, and the original sound has its volume', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const starts = async () => {
    const plan = (await (await ctx.get(`/projects/${id}/plan`)).json()) as { scenes: Scene[] }
    return [...plan.scenes].sort((a, b) => a.index - b.index).map((s) => s.source_start_ms)
  }
  const rail = page.getByRole('navigation', { name: 'Panels' })

  await page.goto(`/#/p/${id}/captions`)
  await rail.getByRole('button', { name: 'Captions' }).click()
  const shift = page.getByRole('group', { name: 'Move every line' })
  await shift.getByRole('button', { name: '+0.5s' }).click()
  //: The subtitle file has the lines at 1, 4 and 7 s.
  await expect.poll(starts, { message: 'every line half a second later' }).toEqual([1500, 4500, 7500])
  await expect(shift.getByRole('button', { name: /^Reset/ })).toBeEnabled()

  //: + beside the size, on the card above the look button — the size read as a number, 12
  //: being 1×, and a tenth more being 13.2.
  //: The size is a list now, its button named for what it shows ("Size: 12").
  const size = page.getByRole('group', { name: 'Caption size' })
  const shown = (group = size) => group.getByRole('button', { name: /^Size:/ })
  const scale = Number(await shown().textContent()) / 12
  await size.getByRole('button', { name: 'Bigger captions' }).click()
  const bigger = String(Math.round(Math.round((scale + 0.1) * 10) / 10 * 12 * 10) / 10)
  await expect(shown()).toHaveText(bigger)

  await page.reload()
  await rail.getByRole('button', { name: 'Captions' }).click()
  await expect(shown(page.getByRole('group', { name: 'Caption size' }))).toHaveText(bigger)

  await rail.getByRole('button', { name: 'Audio' }).click()
  const original = page.getByRole('region', { name: 'Original audio' })
  await expect(original).toBeVisible()
  await expect(original.getByText('Volume')).toBeVisible()
  await ctx.dispose()
})

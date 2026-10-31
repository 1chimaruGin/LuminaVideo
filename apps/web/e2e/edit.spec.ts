/**
 * Editing the video from the bar over the timeline: Split at the playhead makes two clips,
 * Undo puts the one back, and the timeline zooms in and fits the whole video again.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

test('Split makes two clips at the playhead, Undo makes one again, and the timeline zooms', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const clips = async () => {
    const sequence = (await (await ctx.get(`/projects/${id}/sequence`)).json()) as {
      clips: { in_ms: number; out_ms: number }[]
    }
    return sequence.clips.map((c) => [c.in_ms, c.out_ms])
  }

  await page.goto(`/#/p/${id}/captions`)
  await expect(page.locator('video[data-framed]')).toBeVisible()
  const [whole] = await clips()

  //: Split at 2 s: the same video, in two clips that meet there.
  await page.keyboard.press('l')
  await page.keyboard.press('l')
  await expect(page.locator('.ed2-clock:visible b')).toHaveText('0:02.00')
  await page.getByRole('button', { name: /^Split/ }).filter({ visible: true }).click()
  await expect
    .poll(clips, { message: 'two clips, meeting at 2 s' })
    .toEqual([
      [whole![0], 2000],
      [2000, whole![1]],
    ])

  await page.getByRole('button', { name: 'Undo', exact: true }).filter({ visible: true }).first().click()
  await expect.poll(clips, { message: 'one clip again' }).toEqual([whole])

  const zoom = page.getByRole('slider', { name: 'Zoom the timeline' })
  await zoom.fill('4')
  await expect(zoom).toHaveValue('4')
  await page.getByRole('button', { name: 'Fit', exact: true }).filter({ visible: true }).last().click()
  await expect(zoom).toHaveValue('1')
  await ctx.dispose()
})

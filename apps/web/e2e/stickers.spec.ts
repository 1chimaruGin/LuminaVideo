/**
 * Stickers: picked from the catalogue, played on the picture where the export burns them in,
 * dragged into place, set to play once, kept across a reload, and gone when removed.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

type Project = {
  stickers?: {
    layers: {
      sticker: string
      loop: boolean
      start_ms: number
      end_ms: number | null
      at: Record<string, { x: number; y: number }>
    }[]
  }
}

test('a subscribe sticker is added, shown, moved, set to play once, kept, and removed', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const project = async () => (await (await ctx.get(`/projects/${id}`)).json()) as Project
  const rail = page.getByRole('navigation', { name: 'Panels' })
  const panel = page.getByRole('region', { name: 'Stickers on the video' })

  await page.goto(`/#/p/${id}/captions`)

  //: From the catalogue, at the playhead — the start of the video — for at least four seconds.
  await rail.getByRole('button', { name: 'Stickers' }).click()
  await panel.getByRole('button', { name: 'Add Subscribe · bell, Minimal' }).click()
  await expect
    .poll(async () => (await project()).stickers?.layers.map((l) => [l.sticker, l.loop, l.start_ms]), {
      message: 'the sticker is saved',
    })
    .toEqual([['subscribe-bell/minimal', true, 0]])

  //: On the picture, playing the catalogue's own file — loaded, not a broken box.
  const onPicture = page.locator('.ed-video .ed-sticker-box[data-sticker="subscribe-bell/minimal"]')
  await expect(onPicture).toBeVisible()
  await expect
    .poll(() => onPicture.locator('video').evaluate((v: HTMLVideoElement) => v.readyState), {
      message: 'its file loads',
    })
    .toBeGreaterThanOrEqual(2)

  //: Dragged up the picture: it is saved where it was let go, in this shape.
  const box = (await onPicture.boundingBox())!
  const [x0, y0] = [box.x + box.width / 2, box.y + box.height / 2]
  await page.mouse.move(x0, y0)
  await page.mouse.down()
  await page.mouse.move(x0, y0 - 20, { steps: 4 })
  await page.mouse.move(x0, y0 - 60, { steps: 4 })
  await page.mouse.up()
  await expect
    .poll(async () => Object.values((await project()).stickers?.layers[0]?.at ?? {})[0]?.y ?? 1, {
      message: 'its new spot is saved',
    })
    .toBeLessThan(0.75)

  //: Played once, it holds its last frame instead of starting over.
  await panel.getByRole('checkbox', { name: 'Repeat' }).uncheck()
  await expect
    .poll(async () => (await project()).stickers?.layers[0]?.loop, { message: 'play-once is saved' })
    .toBe(false)

  //: No lane of its own on the timeline: timed in its panel, as text is.
  await expect(page.locator('.ed2-lane[data-lane="stickers"]')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Timeline' }).getByText('Stickers', { exact: true })).toHaveCount(0)

  await page.reload()
  await expect(onPicture).toBeVisible()
  await rail.getByRole('button', { name: 'Stickers' }).click()
  await expect(panel.getByRole('checkbox', { name: 'Repeat' })).not.toBeChecked()

  await panel.getByTitle('Remove').click()
  await expect
    .poll(async () => (await project()).stickers?.layers.length ?? 0, { message: 'it is removed' })
    .toBe(0)
  await expect(onPicture).toHaveCount(0)
  await ctx.dispose()
})

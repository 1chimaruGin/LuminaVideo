/**
 * Three panels: the picture in a middle band and the same moment above and below it, chosen
 * from the Background panel — saved for the shape, drawn in the preview, and each side panel
 * moved by dragging it and zoomed by scrolling over it.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

type Framing = {
  panels?: boolean
  panel_size?: number
  top_x?: number
  top_zoom?: number
  bottom_zoom?: number
  top_image?: string | null
  bottom_none?: boolean
  background?: string
  background_image?: string | null
}

test('Three panels are chosen, drawn, and each side panel moved and zoomed on its own', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const saved = async () => {
    const project = (await (await ctx.get(`/projects/${id}`)).json()) as {
      framing?: Record<string, Framing>
    }
    return project.framing?.['9:16'] ?? null
  }

  await page.goto(`/#/p/${id}/captions`)
  await page.getByRole('button', { name: /^Shape:/ }).click()
  await page.getByRole('menuitemradio', { name: /^9:16/ }).click()
  await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Background' }).click()
  const panel = page.getByRole('region', { name: 'Background' })

  await panel.getByRole('radio', { name: 'Three panels' }).click()
  await expect(panel.getByRole('radio', { name: 'Three panels' })).toHaveAttribute('aria-checked', 'true')
  await expect.poll(async () => (await saved())?.panels ?? false, { message: 'three panels are saved' }).toBe(true)

  //: A band at the top and one at the bottom, each a quarter of the frame.
  const frame = (await page.locator('.ed-video').boundingBox())!
  const top = page.locator('canvas[data-panel="top"]')
  const bottom = page.locator('canvas[data-panel="bottom"]')
  await expect(top).toBeVisible()
  await expect(bottom).toBeVisible()
  //: Within the frame's one-pixel edge.
  const t = (await top.boundingBox())!
  expect(Math.abs(t.y - frame.y)).toBeLessThan(2)
  expect(t.height / frame.height).toBeCloseTo(0.25, 1)
  const b = (await bottom.boundingBox())!
  expect(Math.abs(b.y + b.height - (frame.y + frame.height))).toBeLessThan(2)

  //: Zoomed from the panel, then moved by hand: the cover hangs past the band to move along.
  await panel.getByRole('slider', { name: 'Zoom the top panel' }).fill('3')
  await expect.poll(async () => (await saved())?.top_zoom ?? 1, { message: 'the top zoom is saved' }).toBe(3)
  await page.mouse.move(t.x + t.width / 2, t.y + t.height / 2)
  await page.mouse.down()
  await page.mouse.move(t.x + t.width / 2 + 20, t.y + t.height / 2, { steps: 5 })
  await page.mouse.move(t.x + t.width / 2 + 60, t.y + t.height / 2, { steps: 5 })
  await page.mouse.up()
  await expect
    .poll(async () => (await saved())?.top_x ?? 0.5, { message: 'dragging right shows more of the left' })
    .toBeLessThan(0.5)

  //: Scrolling over the bottom panel zooms that panel only.
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2)
  await page.mouse.wheel(0, -200)
  await expect.poll(async () => (await saved())?.bottom_zoom ?? 1, { message: 'the scroll zoomed the bottom' }).toBeGreaterThan(1)

  //: A picture of the creator's own in the top panel, in place of the video.
  await panel.getByLabel('A picture for the top panel').setInputFiles({
    name: 'title.png',
    mimeType: 'image/png',
    buffer: Buffer.from(PNG, 'base64'),
  })
  await expect.poll(async () => (await saved())?.top_image ?? null, { message: 'the picture is put in' }).toBeTruthy()
  const shows = panel.getByRole('radiogroup', { name: 'What the top panel shows' })
  await expect(shows.getByRole('radio', { name: /Picture/ })).toHaveAttribute('aria-checked', 'true')

  //: Still three panels, and the picture, after a reload.
  await page.reload()
  await expect(page.locator('canvas[data-panel="top"]')).toBeVisible()

  //: And back to the video.
  await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Background' }).click()
  await page
    .getByRole('region', { name: 'Background' })
    .getByRole('radiogroup', { name: 'What the top panel shows' })
    .getByRole('radio', { name: 'Video' })
    .click()
  await expect.poll(async () => (await saved())?.top_image ?? null, { message: 'the video is back' }).toBeNull()

  //: Nothing in the bottom panel: its zoom goes, as there is nothing to zoom.
  const bottomShows = page
    .getByRole('region', { name: 'Background' })
    .getByRole('radiogroup', { name: 'What the bottom panel shows' })
  await bottomShows.getByRole('radio', { name: 'None' }).click()
  await expect(bottomShows.getByRole('radio', { name: 'None' })).toHaveAttribute('aria-checked', 'true')
  await expect.poll(async () => (await saved())?.bottom_none ?? false, { message: 'an empty panel is saved' }).toBe(true)
  await expect(page.getByRole('slider', { name: 'Zoom the bottom panel' })).toHaveCount(0)

  //: A picture behind the footage, from the Background's Image tab.
  const background = page.getByRole('region', { name: 'Background' })
  await background.getByRole('tab', { name: 'Image' }).click()
  await background.getByLabel('A picture for the background').setInputFiles({
    name: 'backdrop.png',
    mimeType: 'image/png',
    buffer: Buffer.from(PNG, 'base64'),
  })
  await expect
    .poll(async () => {
      const f = await saved()
      return f ? [f.background, Boolean(f.background_image)] : null
    }, { message: 'the picture is the background' })
    .toEqual(['image', true])
  await expect(page.locator('.ed-backdrop-picture')).toBeVisible()
  await expect(background.getByText('Change picture')).toBeVisible()
})

//: An 8x8 orange PNG.
const PNG =
  'iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAACXBIWXMAAAABAAAAAQBPJcTWAAAAE0lEQVR4nGP8t4QBK2DBLjxYJQBQ2QHAh31BLAAAAABJRU5ErkJggg=='

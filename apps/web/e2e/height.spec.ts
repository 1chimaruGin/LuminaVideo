/**
 * The editor's height: down to the window's bottom, and the timeline's share of it dragged by
 * its top edge — more picture for a 9:16 video, more lanes when timing — kept after a reload
 * and put back by a double click.
 */
import { expect, test, type Page } from '@playwright/test'

import { signUp, subtitled } from './helpers'

//: In the editor's own pixels: the page is drawn zoomed (`--ed-zoom`), and the timeline's
//: heights are set in those, not in the screen's.
const heightOf = (page: Page, selector: string) =>
  page.locator(selector).first().evaluate((el) => (el as HTMLElement).offsetHeight)
const zoomOf = (page: Page) =>
  page.locator('.ed-page > .ed2').evaluate((el) => (el as HTMLElement).currentCSSZoom || 1)

test('the timeline is dragged shorter for a bigger picture, kept, and put back', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 950 })
  const { token } = await signUp(page)
  const id = await subtitled(token)
  await page.goto(`/#/p/${id}/captions`)
  await page.getByRole('button', { name: /^Shape:/ }).click()
  await page.getByRole('menuitemradio', { name: /^9:16/ }).click()

  const editor = page.locator('.ed-page > .ed2')
  const grip = page.getByRole('separator', { name: 'Timeline height' })
  await expect(grip).toBeVisible()

  //: The editor ends just above the window's bottom, not 280 px guessed short of it.
  const box = (await editor.boundingBox())!
  expect(950 - (box.y + box.height)).toBeGreaterThanOrEqual(0)
  expect(950 - (box.y + box.height)).toBeLessThanOrEqual(24)

  const before = await heightOf(page, '.ed2-view .ed-video')
  const timeline = await heightOf(page, '.ed2-time')
  expect(timeline).toBe(236)

  //: Dragged down by 100 of the editor's pixels: the timeline gives that to the picture.
  const z = await zoomOf(page)
  const g = (await grip.boundingBox())!
  await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2)
  await page.mouse.down()
  await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2 + 100 * z, { steps: 5 })
  await page.mouse.up()
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(136)
  expect(await heightOf(page, '.ed2-view .ed-video')).toBeGreaterThan(before + 80)
  //: Never past the captions lane, however far it is dragged.
  const h = (await grip.boundingBox())!
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2)
  await page.mouse.down()
  await page.mouse.move(h.x + h.width / 2, h.y + 300, { steps: 5 })
  await page.mouse.up()
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(112)
  await expect(page.getByRole('region', { name: 'Timeline' }).getByText('Captions')).toBeVisible()

  //: Kept for the next visit.
  await page.reload()
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(112)

  //: The arrow keys move it too, and a double click puts it back.
  await grip.focus()
  await page.keyboard.press('ArrowUp')
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(128)
  await grip.dblclick()
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(236)
})

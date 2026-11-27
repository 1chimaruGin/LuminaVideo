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

test('in a short window the lanes scroll, so the music lane can still be reached', async ({ page }) => {
  //: Short enough that the timeline is held to its share of the editor, under its lanes.
  await page.setViewportSize({ width: 1600, height: 640 })
  const { token } = await signUp(page)
  const id = await subtitled(token)
  await page.goto(`/#/p/${id}/captions`)
  const lanes = page.locator('.ed2-lanes')
  const music = page.locator('.ed2-lane[data-lane="music"]')
  await expect(music).toBeAttached()
  //: The lanes are taller than the room they have — and scroll, rather than being cut off.
  expect(await lanes.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true)
  await music.scrollIntoViewIfNeeded()
  const box = (await lanes.boundingBox())!
  const m = (await music.boundingBox())!
  expect(m.y + m.height).toBeLessThanOrEqual(box.y + box.height + 1)
  await expect(page.getByRole('region', { name: 'Timeline' }).getByText('Music', { exact: true })).toBeInViewport()
})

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

  //: As tall as its lanes: the last of them, the music, ends inside it rather than under the
  //: window's edge — a fixed 236 px cut it off once the creator's voice had a lane of its own.
  const fits = async () => {
    const time = (await page.locator('.ed2-time').boundingBox())!
    const music = (await page.locator('.ed2-lane[data-lane="music"]').boundingBox())!
    return time.y + time.height - (music.y + music.height)
  }
  await expect.poll(fits, { message: 'the music lane is inside the timeline' }).toBeGreaterThanOrEqual(0)
  const timeline = await heightOf(page, '.ed2-time')
  expect(timeline).toBeGreaterThan(236)
  const before = await heightOf(page, '.ed2-view .ed-video')

  //: Dragged down by 100 of the editor's pixels: the timeline gives that to the picture.
  const z = await zoomOf(page)
  const g = (await grip.boundingBox())!
  await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2)
  await page.mouse.down()
  await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2 + 100 * z, { steps: 5 })
  await page.mouse.up()
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(timeline - 100)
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
  await expect.poll(() => heightOf(page, '.ed2-time')).toBe(timeline)
})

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

test('in a short window every lane shows, the music lane included', async ({ page }) => {
  //: The editor at its smallest (600 px, below which the page scrolls instead), where a fixed
  //: 236 px timeline cut the music lane off once the creator's voice had a lane.
  await page.setViewportSize({ width: 1600, height: 640 })
  const { token } = await signUp(page)
  const id = await subtitled(token)
  await page.goto(`/#/p/${id}/captions`)
  const lanes = page.locator('.ed2-lanes')
  const music = page.locator('.ed2-lane[data-lane="music"]')
  await expect(music).toBeAttached()
  //: Every lane in view, the music's included, with nothing to scroll.
  await expect
    .poll(async () => {
      const box = (await lanes.boundingBox())!
      const m = (await music.boundingBox())!
      return box.y + box.height - (m.y + m.height)
    }, { message: 'the music lane is inside the timeline' })
    .toBeGreaterThanOrEqual(0)
  expect(await lanes.evaluate((el) => el.scrollTop)).toBe(0)
  //: And the timeline inside the editor, not run past its bottom.
  const editor = (await page.locator('.ed-page > .ed2').boundingBox())!
  const time = (await page.locator('.ed2-time').boundingBox())!
  expect(time.y + time.height).toBeLessThanOrEqual(editor.y + editor.height + 1)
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
  //: window's edge — a fixed 236 px cuts it off as soon as there is one lane more.
  const fits = async () => {
    const time = (await page.locator('.ed2-time').boundingBox())!
    const music = (await page.locator('.ed2-lane[data-lane="music"]').boundingBox())!
    return time.y + time.height - (music.y + music.height)
  }
  await expect.poll(fits, { message: 'the music lane is inside the timeline' }).toBeGreaterThanOrEqual(0)
  const timeline = await heightOf(page, '.ed2-time')
  //: Room for the drag below, which takes 100 px off it and must not reach the captions lane.
  expect(timeline).toBeGreaterThan(112 + 100)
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
  //: Fitted to its lanes again — measured anew, so within a pixel of the first time.
  await expect
    .poll(async () => Math.abs((await heightOf(page, '.ed2-time')) - timeline))
    .toBeLessThanOrEqual(1)
})

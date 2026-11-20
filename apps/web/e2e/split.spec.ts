/**
 * Splitting a long video into episodes: where each episode starts and ends is typed in its
 * own row, which moves the cut between it and the next — on the bar too — and a time past the
 * cuts either side is refused with why. The cut lands where it was typed when cut.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, splitting } from './helpers'

type Split = { state: string; episodes: { start_ms: number; end_ms: number }[] }

test('an episode’s start and end are typed, and the cut is made there', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await splitting(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const split = async () => (await (await ctx.get(`/splits/${id}`)).json()) as Split

  await page.goto(`/#/split?id=${id}`)
  const episodes = page.getByRole('region', { name: 'Episodes' })
  const firstEnd = episodes.getByRole('textbox', { name: /^Where Episode 1 ends/ })
  const secondStart = episodes.getByRole('textbox', { name: /^Where Episode 2 starts/ })
  await expect(firstEnd).toBeVisible()
  //: The first starts at 0:00 and the last ends with the video: shown, not typed.
  await expect(episodes.getByRole('textbox', { name: /^Where Episode 1 starts/ })).toHaveCount(0)

  //: Typed in the first episode's end: the second now starts there too.
  await firstEnd.fill('0:12')
  await firstEnd.press('Enter')
  await expect(firstEnd).toHaveValue('0:12')
  await expect(secondStart).toHaveValue('0:12')

  //: And from the second's start, the same cut, back again.
  await secondStart.fill('0:14')
  await secondStart.press('Enter')
  await expect(firstEnd).toHaveValue('0:14')

  //: Not a time, or past the cut after it: put back, with why.
  await firstEnd.fill('soon')
  await firstEnd.press('Enter')
  await expect(episodes.getByRole('alert')).toHaveText('Type a time, like 10:16')
  await expect(firstEnd).toHaveValue('0:14')
  await firstEnd.fill('0:40')
  await firstEnd.press('Enter')
  await expect(episodes.getByRole('alert')).toContainText('Between 0:00 and')
  await expect(firstEnd).toHaveValue('0:14')

  //: Cut: the first episode is cut where it was typed.
  await page.getByRole('button', { name: /^Cut into/ }).click()
  await expect
    .poll(async () => (await split()).episodes[0]?.end_ms, { message: 'cut at 0:14', timeout: 60_000 })
    .toBe(14_000)
  await ctx.dispose()
})

test('on the bar, a click on a cut’s line plays there, its knob plays around it, and dragging the knob moves it', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await splitting(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  //: The bar spans the video's measured length, which is what a place on it is read against.
  const seconds =
    ((await (await ctx.get(`/splits/${id}`)).json()) as { duration_ms: number }).duration_ms / 1000
  await ctx.dispose()
  await page.goto(`/#/split?id=${id}`)
  const firstEnd = page
    .getByRole('region', { name: 'Episodes' })
    .getByRole('textbox', { name: /^Where Episode 1 ends/ })
  //: Clear of the next cut by more than an episode's shortest, so dragging it is allowed.
  await firstEnd.fill('0:14')
  await firstEnd.press('Enter')
  await expect(firstEnd).toHaveValue('0:14')

  const whole = page.getByRole('group', { name: 'The whole video, with its cuts' })
  //: The mouse works in the window, and the page's footer stays over its bottom edge: the bar
  //: is brought to the middle, clear of both.
  await whole.evaluate((e) => e.scrollIntoView({ block: 'center' }))
  const bar = (await whole.boundingBox())!
  const knob = (await page.getByRole('button', { name: /^Cut at 0:14\./ }).boundingBox())!
  const xAt = (at: number) => bar.x + (bar.width * at) / seconds
  const player = page.locator('video')
  //: How far the playhead is from `at`; it may run on a little once it plays.
  const off = (at: number) => () =>
    player.evaluate((v: HTMLVideoElement, s) => Math.abs(v.currentTime - s), at)
  await expect
    .poll(() => player.evaluate((v: HTMLVideoElement) => v.readyState), { message: 'the video loads' })
    .toBeGreaterThan(0)

  //: Low on the line, where the cut's button used to swallow the click: the wave takes it.
  await page.mouse.click(xAt(14), bar.y + bar.height * 0.8)
  await expect.poll(off(14), { message: 'plays at the cut' }).toBeLessThan(1.5)

  //: The knob, clicked: from three seconds before the cut, and the cut stays where it was.
  await page.mouse.click(knob.x + knob.width / 2, knob.y + 7)
  await expect.poll(off(11), { message: 'plays from before the cut' }).toBeLessThan(1.5)
  await expect(firstEnd).toHaveValue('0:14')

  //: And selected by that click: the arrow keys step it a keyframe — a second here — each way.
  const cut = page.getByRole('button', { name: /^Cut at 0:14\./ })
  await expect(cut).toBeFocused()
  //: The picture goes with it, held still on the frame the cut is on.
  await page.keyboard.press('ArrowRight')
  await expect(firstEnd).toHaveValue('0:15')
  await expect.poll(off(15), { message: 'shows the cut’s frame' }).toBeLessThan(0.1)
  await page.keyboard.press('ArrowLeft')
  await expect(firstEnd).toHaveValue('0:14')
  await expect.poll(off(14), { message: 'shows the cut’s frame' }).toBeLessThan(0.1)
  expect(await player.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true)

  //: The knob, dragged: the cut moves, onto a place it can be cut.
  await page.mouse.move(knob.x + knob.width / 2, knob.y + 7)
  await page.mouse.down()
  await page.mouse.move(xAt(16), knob.y + 7, { steps: 8 })
  await page.mouse.up()
  await expect(firstEnd).toHaveValue(/^0:1[567]$/)
  const landed = Number((await firstEnd.inputValue()).split(':')[1])
  await expect.poll(off(landed), { message: 'shows where the cut was dropped' }).toBeLessThan(0.1)
})

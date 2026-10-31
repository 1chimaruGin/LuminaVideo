/**
 * Playing the video in the subtitle editor: the keys every editor has (J and L a second,
 * Shift and an arrow a second, space plays and pauses), the buttons beside the clock, and
 * marking a line's start and end with [ and ] while listening — the way captioning is done.
 */
import { expect, request, test } from '@playwright/test'

import { API, BURMESE, signUp, subtitled } from './helpers'

type Scene = { index: number; source_start_ms: number | null; duration_ms: number }

test('the keys and buttons move the playhead, play and pause, and [ and ] mark a line', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const times = async () => {
    const plan = (await (await ctx.get(`/projects/${id}/plan`)).json()) as { scenes: Scene[] }
    return [...plan.scenes]
      .sort((a, b) => a.index - b.index)
      .map((s) => [s.source_start_ms, (s.source_start_ms ?? 0) + s.duration_ms])
  }

  await page.goto(`/#/p/${id}/captions`)
  //: The clock beside the play button; a phone's is drawn too, and hidden here.
  const clock = page.locator('.ed2-clock:visible b')
  await expect(clock).toHaveText('0:00.00')
  //: The video ready to be played: without it there is nothing to move.
  await expect(page.locator('video[data-framed]')).toBeVisible()

  await page.keyboard.press('l')
  await expect(clock).toHaveText('0:01.00')
  await page.keyboard.press('Shift+ArrowRight')
  await expect(clock).toHaveText('0:02.00')
  await page.keyboard.press('j')
  await expect(clock).toHaveText('0:01.00')
  await page.getByRole('button', { name: 'Forward one second' }).click()
  await expect(clock).toHaveText('0:02.00')

  //: Plays, and the clock runs; paused, it stops where it is.
  await page.getByRole('button', { name: 'Play', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Pause', exact: true })).toBeVisible()
  await expect
    .poll(async () => (await clock.textContent()) ?? '', { message: 'the clock runs while it plays' })
    .not.toBe('0:02.00')
  await page.getByRole('button', { name: 'Pause', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Play', exact: true })).toBeVisible()
  const stopped = await clock.textContent()
  await page.waitForTimeout(400)
  await expect(clock).toHaveText(stopped!)

  //: Back to the start, then [ and ] on the second line (4–6 s in the subtitle file): ] at
  //: 5 s ends it there, and [ in the gap before it, at 3 s, starts the line coming up.
  for (let i = 0; i < 10; i++) await page.keyboard.press('j')
  await expect(clock).toHaveText('0:00.00')
  for (let i = 0; i < 5; i++) await page.keyboard.press('l')
  await expect(clock).toHaveText('0:05.00')
  await page.keyboard.press(']')
  await page.keyboard.press('j')
  await page.keyboard.press('j')
  await expect(clock).toHaveText('0:03.00')
  await page.keyboard.press('[')
  await expect
    .poll(times, { message: 'the second line marked from 3 s to 5 s, the others untouched' })
    .toEqual([
      [1000, 3000],
      [3000, 5000],
      [7000, 9000],
    ])
  await ctx.dispose()
})

test('in an edited video, the playhead moves through the edit and playing steps over the cut', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  //: Cut 3–6 s out of the upload: the second line (4–6 s) goes with it, and the third
  //: (7–9 s in the upload) plays at 4–6 s of the finished video.
  const sequence = (await (await ctx.get(`/projects/${id}/sequence`)).json()) as {
    clips: { asset_id: string }[]
  }
  const asset = sequence.clips[0]!.asset_id
  const cut = await ctx.put(`/projects/${id}/sequence`, {
    data: {
      clips: [
        { id: 'before', asset_id: asset, in_ms: 0, out_ms: 3000 },
        { id: 'after', asset_id: asset, in_ms: 6000, out_ms: 12000 },
      ],
    },
  })
  expect(cut.status(), await cut.text()).toBe(200)

  await page.goto(`/#/p/${id}/captions`)
  const clock = page.locator('.ed2-clock:visible b')
  const video = page.locator('video[data-framed]')
  await expect(video).toBeVisible()
  //: Where the upload is, in milliseconds — the finished video's time mapped through the edit.
  const upload = () => video.evaluate((v: HTMLVideoElement) => Math.round(v.currentTime * 1000))

  for (let i = 0; i < 4; i++) await page.keyboard.press('l')
  await expect(clock).toHaveText('0:04.00')
  await expect.poll(upload, { message: '4 s into the edit is 7 s into the upload' }).toBe(7000)
  //: The visible one: the picture also holds a hidden copy of each caption, to measure it.
  await expect(
    page.locator('.ed-video').getByText(BURMESE[2]!, { exact: true }).filter({ visible: true }).first(),
  ).toBeVisible()

  //: Played from 2 s, across the cut at 3 s: the upload jumps from 3 s to 6 s, and the clock
  //: carries on from 3 s — three seconds behind the upload, not level with it.
  await page.keyboard.press('j')
  await page.keyboard.press('j')
  await expect(clock).toHaveText('0:02.00')
  await page.getByRole('button', { name: 'Play', exact: true }).click()
  await expect.poll(upload, { message: 'playing reaches past the cut', timeout: 10_000 }).toBeGreaterThan(6300)
  await page.getByRole('button', { name: 'Pause', exact: true }).click()
  const at = await upload()
  const shown = (await clock.textContent())!
  const [m, s] = shown.split(':')
  const clockMs = Math.round((Number(m) * 60 + Number(s)) * 1000)
  expect(Math.abs(at - clockMs - 3000)).toBeLessThan(300)
  await ctx.dispose()
})

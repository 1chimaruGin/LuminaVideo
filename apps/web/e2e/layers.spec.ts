/**
 * Text on the video and blurs: each added from its panel, shown on the picture, saved once the
 * editing pauses, still there after a reload, and gone when removed.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

type Project = {
  texts?: { layers: { text: string | null; at: Record<string, { x: number; y: number }> }[] }
  blurs?: { regions: { x: number; y: number; w: number; h: number }[] }
}

//: A title in Burmese, long enough to wrap: "Yangon's markets — part one: the morning market".
const TITLE = 'ရန်ကုန်မြို့ရဲ့ ဈေးများ — အပိုင်း ၁: မနက်ခင်းဈေးကို လမ်းလျှောက်ကြည့်ခြင်း'

test('a title and a blur are added, shown, saved, kept across a reload, and removed', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const project = async () => (await (await ctx.get(`/projects/${id}`)).json()) as Project
  const rail = page.getByRole('navigation', { name: 'Panels' })

  await page.goto(`/#/p/${id}/captions`)

  //: Text: added with its placeholder words, then given its own.
  await rail.getByRole('button', { name: 'Text' }).click()
  const texts = page.getByRole('region', { name: 'Text on the video' })
  await texts.getByRole('button', { name: '+ Add text' }).click()
  await expect
    .poll(async () => (await project()).texts?.layers.map((l) => l.text), { message: 'the new text is saved' })
    .toEqual(['Your text'])
  await texts.locator('textarea').first().fill(TITLE)
  await expect
    .poll(async () => (await project()).texts?.layers.map((l) => l.text), { message: 'its words are saved' })
    .toEqual([TITLE])
  //: On the picture, from the start of the video, where the playhead is.
  await expect(page.locator('.ed-video').getByText(TITLE).first()).toBeVisible()

  //: A blur: across the bottom of the picture, where a burnt-in subtitle nearly always is.
  await rail.getByRole('button', { name: 'Blur' }).click()
  const blurs = page.getByRole('region', { name: 'Blur parts of the video' })
  await blurs.getByRole('button', { name: '+ Add blur' }).click()
  await expect
    .poll(async () => (await project()).blurs?.regions.map((b) => [b.x, b.y, b.w, b.h]), {
      message: 'the blur is saved',
    })
    .toEqual([[0.1, 0.78, 0.8, 0.14]])

  await page.reload()
  await rail.getByRole('button', { name: 'Text' }).click()
  await expect(page.getByRole('region', { name: 'Text on the video' }).locator('textarea').first()).toHaveValue(TITLE)
  await rail.getByRole('button', { name: 'Blur' }).click()
  await expect(page.getByRole('region', { name: 'Blur parts of the video' }).getByTitle('Remove')).toHaveCount(1)

  //: Removed, each is gone from the saved project too.
  await page.getByRole('region', { name: 'Blur parts of the video' }).getByTitle('Remove').click()
  await rail.getByRole('button', { name: 'Text' }).click()
  await page.getByRole('region', { name: 'Text on the video' }).getByTitle('Remove').click()
  await expect
    .poll(async () => {
      const p = await project()
      return [p.texts?.layers.length ?? 0, p.blurs?.regions.length ?? 0]
    }, { message: 'both are removed' })
    .toEqual([0, 0])
  await expect(page.locator('.ed-video').getByText(TITLE)).toHaveCount(0)
  await ctx.dispose()
})

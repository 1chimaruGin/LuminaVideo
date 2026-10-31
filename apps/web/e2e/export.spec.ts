/**
 * Export, end to end: the button in the editor makes the video in the shape being edited and
 * opens the delivery page, which shows it being made and then offers it to download. Real
 * work in the render pool — the captions drawn by Chromium, the video put together by ffmpeg —
 * on a twelve-second clip.
 */
import { expect, test } from '@playwright/test'

import { BURMESE, signUp, subtitled } from './helpers'

test('Export makes the video and the delivery page offers it once it is made', async ({
  page,
}) => {
  //: A render is minutes of work at worst, and the render pool takes one at a time.
  test.setTimeout(240_000)
  const { token } = await signUp(page)
  const id = await subtitled(token)

  await page.goto(`/#/p/${id}/captions`)
  await expect(page.getByText(BURMESE[0]!, { exact: true }).first()).toBeVisible()
  await page.locator('.ed2-export').click()

  await expect(page).toHaveURL(new RegExp(`#/p/${id}/deliver$`))
  await expect(page.getByRole('heading', { name: 'It’s ready.' })).toBeVisible({
    timeout: 180_000,
  })
  await expect(page.getByRole('link', { name: /Download/ }).first()).toBeVisible()
  //: The step strip says so too: an export ticks Export.
  await expect(
    page.getByRole('navigation', { name: 'Steps' }).getByRole('button', { name: /✓\s*Export/ }),
  ).toBeVisible()
})

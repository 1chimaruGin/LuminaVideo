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
  //: Export opens the file's size and quality first; the button under them makes it.
  await page.locator('.ed2-export').click()
  const dialog = page.getByRole('dialog', { name: 'Export' })
  //: This browser is the default where it can make the video; this is the server's export.
  await dialog.getByRole('radiogroup', { name: 'Where' }).getByRole('radio', { name: 'Our server' }).click()
  await dialog.getByRole('radiogroup', { name: 'Size' }).getByRole('radio', { name: '720p' }).click()
  await dialog
    .getByRole('radiogroup', { name: 'Quality' })
    .getByRole('radio', { name: 'Smaller' })
    .click()
  await expect(dialog.getByRole('radio', { name: 'Smaller' })).toHaveAttribute('aria-checked', 'true')
  await dialog.getByRole('button', { name: /^Export/ }).click()

  await expect(page).toHaveURL(new RegExp(`#/p/${id}/deliver$`))
  await expect(page.getByRole('heading', { name: 'It’s ready.' })).toBeVisible({
    timeout: 180_000,
  })
  await expect(page.getByRole('link', { name: /Download/ }).first()).toBeVisible()
  //: The step bar is on Export. (Its finished steps carry a check icon, not a "✓" in their
  //: names, and the step being shown is never marked finished.)
  await expect(
    page.getByRole('navigation', { name: 'Steps' }).getByRole('button', { name: 'Export' }),
  ).toHaveAttribute('aria-current', 'step')
})

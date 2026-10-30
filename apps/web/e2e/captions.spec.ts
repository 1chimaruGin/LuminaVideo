/**
 * The subtitle editor, opened on a prepared project: every line on screen in its own script,
 * the long one whole, and the same screen and lines after a reload — a reload in the middle of
 * a subtitle pass must not lose the creator's place.
 */
import { expect, test } from '@playwright/test'

import { BURMESE, signUp, subtitled } from './helpers'

test('every Burmese line is shown, and a reload keeps the screen and the lines', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)

  await page.goto(`/#/p/${id}/captions`)
  for (const line of BURMESE) {
    await expect(page.getByText(line, { exact: true }).first()).toBeVisible()
  }

  await page.reload()
  await expect(page).toHaveURL(new RegExp(`#/p/${id}/captions$`))
  for (const line of BURMESE) {
    await expect(page.getByText(line, { exact: true }).first()).toBeVisible()
  }
})

/**
 * Captions on one row: the long Burmese line, which takes two rows on the picture, shown in
 * pieces one after another while it is said — and the choice kept after a reload, because it
 * is how the channel's captions look (the identity kit), not a setting of one visit.
 */
import { expect, test } from '@playwright/test'

import { BURMESE, signUp, subtitled } from './helpers'

test('one row shows the long line in pieces, in turn, and is kept after a reload', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const rail = page.getByRole('navigation', { name: 'Panels' })
  const rows = page.getByRole('radiogroup', { name: 'Rows per subtitle' })
  //: The words drawn on the picture: the fill copy of the caption, not its outline copies.
  const caption = page.locator('.ed-video .ln:not(.ring):not(.edge)').filter({ visible: true }).first()
  const words = async () => ((await caption.textContent()) ?? '').replace(/\s+/g, ' ').trim()
  const long = BURMESE[1]!

  await page.goto(`/#/p/${id}/captions`)
  await expect(page.locator('video[data-framed]')).toBeVisible()
  //: The subtitle file has the long line from 4 s to 6 s.
  for (let i = 0; i < 4; i++) await page.keyboard.press('l')
  await expect(page.locator('.ed2-clock:visible b')).toHaveText('0:04.00')
  await expect.poll(words, { message: 'two rows: the line whole' }).toBe(long)

  await rail.getByRole('button', { name: 'Captions' }).click()
  await rows.getByRole('radio', { name: 'One' }).click()
  await expect(rows.getByRole('radio', { name: 'One' })).toHaveAttribute('aria-checked', 'true')
  await expect
    .poll(words, { message: 'one row: only the first piece, from the line’s start' })
    .not.toBe(long)
  const first = await words()
  expect(long.startsWith(first)).toBe(true)

  //: Further into the line, a later piece — the same words, carried on.
  await page.keyboard.press('l')
  await expect(page.locator('.ed2-clock:visible b')).toHaveText('0:05.00')
  await expect.poll(words).not.toBe(first)
  expect(long.includes(await words())).toBe(true)

  await page.reload()
  await rail.getByRole('button', { name: 'Captions' }).click()
  await expect(
    page.getByRole('radiogroup', { name: 'Rows per subtitle' }).getByRole('radio', { name: 'One' }),
  ).toHaveAttribute('aria-checked', 'true')
})

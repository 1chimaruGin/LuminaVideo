/**
 * The pace card over the words: a line too fast to read in its language is counted on the
 * toggle, listed in the card by when it plays, and pressing it goes there.
 */
import { expect, test } from '@playwright/test'

import { signUp, subtitled } from './helpers'

test('a line too fast to read is listed in the pace card, and pressing it goes to it', async ({ page }) => {
  const { token } = await signUp(page)
  //: The second line is long and on screen for two seconds: too fast to read in Burmese.
  const id = await subtitled(token)

  await page.goto(`/#/p/${id}/captions`)
  const toggle = page.getByRole('button', { name: /^Pace · \d+ too fast/ })
  await expect(toggle).toBeVisible()
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')

  const card = page.getByRole('region', { name: 'Pace' })
  await expect(card.getByText(/by faster than people can read .* in Burmese\./)).toBeVisible()
  const lines = card.getByRole('list', { name: 'Lines too fast' }).getByRole('listitem')
  await expect(lines.first()).toBeVisible()
  //: Listed by when it starts — 0:04, the second line — and pressing it puts the playhead there.
  await expect(lines.first()).toHaveText(/^0:04/)
  await lines.first().click()
  await expect(page.locator('.ed2-clock:visible b')).toHaveText('0:04.00')
})

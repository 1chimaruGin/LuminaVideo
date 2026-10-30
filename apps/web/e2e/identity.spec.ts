/**
 * The identity kit saves to the channel, not to the screen: a choice made here is still made
 * after a reload, which is the whole promise of setting it once for every video.
 */
import { expect, test } from '@playwright/test'

import { signUp } from './helpers'

test('the watermark and the caption style are kept across a reload', async ({ page }) => {
  await signUp(page)
  await page.goto('/#/identity')
  await expect(page.getByRole('heading', { name: 'Identity kit' })).toBeVisible()

  const marks = page.getByRole('group', { name: 'Watermark' })
  await marks.getByRole('button', { name: 'None' }).click()
  await expect(marks.getByRole('button', { name: 'None' })).toHaveAttribute('aria-pressed', 'true')

  //: Whichever style is not already chosen — the last, unless that is the default.
  const presets = page.locator('.idk-presets button')
  await expect(presets.first()).toBeVisible()
  const unchosen = presets.and(page.locator('[aria-pressed="false"]')).last()
  const name = await unchosen.getAttribute('aria-label')
  await unchosen.click()
  await expect(page.getByRole('button', { name: name!, exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )

  await page.reload()
  await expect(page.getByRole('heading', { name: 'Identity kit' })).toBeVisible()
  await expect(
    page.getByRole('group', { name: 'Watermark' }).getByRole('button', { name: 'None' }),
  ).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('button', { name: name!, exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
})

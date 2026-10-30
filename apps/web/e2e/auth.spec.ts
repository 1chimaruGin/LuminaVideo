/** Signing up, and staying signed in: a closed tab must not cost a creator their session. */
import { expect, test } from '@playwright/test'

import { signUp } from './helpers'

test('a new account is signed in, and still is after a reload', async ({ page }) => {
  await signUp(page)
  await page.reload()
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toHaveCount(0)
  expect(await page.evaluate(() => localStorage.getItem('lumina.token'))).toBeTruthy()
})

/**
 * Moving between a video's steps: the step tabs, the browser's back and forward, and the app's
 * own back arrow — one history, the browser's, with an address on every entry. And after a
 * reload, when the browser holds nothing of ours to go back to, the arrow goes up a step
 * rather than off the site.
 */
import { expect, test } from '@playwright/test'

import { BURMESE, signUp, subtitled } from './helpers'

test('the steps, back and forward move through one history, and a reload keeps it on the site', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const at = (screen: string) => new RegExp(`#/p/${id}/${screen}$`)
  const steps = page.getByRole('navigation', { name: 'Steps' })

  await page.goto(`/#/p/${id}/captions`)
  await expect(page.getByText(BURMESE[0]!, { exact: true }).first()).toBeVisible()

  await steps.getByRole('button', { name: /Words/ }).click()
  await expect(page).toHaveURL(at('recipe'))
  await steps.getByRole('button', { name: /Edit/ }).click()
  await expect(page).toHaveURL(at('captions'))

  await page.goBack()
  await expect(page).toHaveURL(at('recipe'))
  await page.goForward()
  await expect(page).toHaveURL(at('captions'))

  //: The app's arrow is the browser's back, while this session has somewhere to go back to.
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await expect(page).toHaveURL(at('recipe'))

  //: Reloaded, there is nothing of ours behind this entry: `history.back()` would leave the
  //: site. The arrow goes up the lane's steps instead — from the words, to the start.
  await page.reload()
  await expect(page).toHaveURL(at('recipe'))
  await page.getByRole('button', { name: 'Back', exact: true }).click()
  await expect(page).toHaveURL(/127\.0\.0\.1:5174\/#\/start$/)
})

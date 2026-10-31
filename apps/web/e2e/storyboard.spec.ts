/**
 * The storyboard draws itself: opened on a planned explainer, every scene is drawn without
 * anyone pressing "generate" — the product's central mechanic — and none is left drawing or
 * failed. The pictures come from the fake provider, so this costs nothing.
 */
import { expect, test } from '@playwright/test'

import { explained, signUp } from './helpers'

test('opened on a plan, the storyboard draws every scene by itself', async ({ page }) => {
  test.setTimeout(120_000)
  const { token } = await signUp(page)
  const id = await explained(
    token,
    'ရန်ကုန်မြို့ရဲ့ ဈေးတွေမှာ မနက်စောစော ဘာတွေရောင်းကြလဲ၊ ဘယ်လိုအစားအစာတွေက လူကြိုက်အများဆုံးလဲ ဆိုတာ ရှင်းပြတဲ့ ဗီဒီယို',
  )

  await page.goto(`/#/p/${id}/board`)
  const scenes = page.getByRole('button', { name: /^Scene \d+/ })
  await expect(scenes.first()).toBeVisible()
  await expect(page.getByRole('button', { name: /\(drawing\)$/ })).toHaveCount(0, {
    timeout: 90_000,
  })
  await expect(page.getByRole('button', { name: /\(did not finish\)$/ })).toHaveCount(0)
  //: Drawn, not merely not drawing: a board whose draft never started shows neither.
  const count = await scenes.count()
  expect(count).toBeGreaterThan(1)
  for (let i = 0; i < count; i += 1) {
    await expect(scenes.nth(i)).toHaveAttribute('style', /url\(/)
  }
})

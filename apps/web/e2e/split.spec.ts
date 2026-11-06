/**
 * Splitting a long video into episodes: uploaded, measured, cut in two where it is quiet, the
 * episodes named, written, and one of them carried into a new project. All ffmpeg and numpy on
 * the server — nothing here needs an engine, so it runs with the screen tests' empty keys.
 */
import { expect, test } from '@playwright/test'

import { LONG_CLIP, signUp } from './helpers'

test('a long video is split into two named episodes, and one starts a new project', async ({ page }) => {
  await signUp(page)
  await page.goto('/#/start')
  await page.getByRole('button', { name: /Split into episodes/ }).click()
  await expect(page.getByRole('heading', { name: 'Split into episodes' })).toBeVisible()

  await page.getByLabel('What is it called?').fill('ရန်ကုန် ဈေးများ ခရီးစဉ်')
  await page.locator('.sp-drop input[type=file]').setInputFiles(LONG_CLIP)

  //: Measured, and opened on its own address with the first suggestion: forty seconds is one
  //: episode of "about ten minutes".
  await expect(page).toHaveURL(/#\/split\?id=[0-9a-f-]{36}/)
  await expect(page.getByRole('heading', { name: 'ရန်ကုန် ဈေးများ ခရီးစဉ်' })).toBeVisible()
  const go = page.getByRole('button', { name: /^Split into \d+ episodes?$/ })
  await expect(go).toHaveText(/Split into 1 episode$/, { timeout: 30_000 })

  //: Two parts: the cut lands on a keyframe in the quiet between 18 and 22 seconds.
  const suggest = page.getByRole('group', { name: 'Suggest cuts' })
  await suggest.getByRole('combobox').selectOption('parts')
  await suggest.getByRole('spinbutton').fill('2')
  await suggest.getByRole('button', { name: 'Suggest' }).click()
  await expect(go).toHaveText(/Split into 2 episodes$/)
  const cut = page.getByRole('button', { name: /^Cut at 0:(19|20|21)\./ })
  await expect(cut).toBeVisible()

  //: Moved a keyframe later with the arrow key, and back again.
  const before = await cut.getAttribute('aria-label')
  await cut.focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.locator('.sp-cut')).not.toHaveAttribute('aria-label', before!)
  await page.keyboard.press('ArrowLeft')
  await expect(page.locator('.sp-cut')).toHaveAttribute('aria-label', before!)

  const list = page.getByRole('list', { name: 'Episodes' })
  await list.getByLabel('Name of episode 1').fill('မနက်ခင်း ဈေးထဲ လမ်းလျှောက်ခြင်း')
  await go.click()

  await expect(page.getByText('Every episode is cut.')).toBeVisible({ timeout: 60_000 })
  await expect(list.getByRole('link', { name: 'Download' })).toHaveCount(2)
  await expect(list.getByLabel('Name of episode 1')).toHaveValue('မနက်ခင်း ဈေးထဲ လမ်းလျှောက်ခြင်း')

  //: Kept across a reload: the split is the server's, not the page's.
  await page.reload()
  await expect(page.getByText('Every episode is cut.')).toBeVisible()

  //: The second episode, carried into a new video's form as the video already chosen.
  await list.locator('li').nth(1).getByRole('button', { name: 'Start a project' }).click()
  await page.getByRole('list', { name: 'Kind of video' }).getByRole('listitem').filter({ hasText: 'Subtitle' }).click()
  await expect(page.getByText(/Already uploaded/).first()).toBeVisible()
})

test('a cut is removed from its episode or with the Delete key, and the names stay with their episodes', async ({ page }) => {
  await signUp(page)
  await page.goto('/#/start')
  await page.getByRole('button', { name: /Split into episodes/ }).click()
  await page.getByLabel('What is it called?').fill('မန္တလေး နန်းတော် ခရီးစဉ်')
  await page.locator('.sp-drop input[type=file]').setInputFiles(LONG_CLIP)
  const go = page.getByRole('button', { name: /^Split into \d+ episodes?$/ })
  await expect(go).toHaveText(/Split into 1 episode$/, { timeout: 30_000 })

  const suggest = page.getByRole('group', { name: 'Suggest cuts' })
  await suggest.getByRole('combobox').selectOption('parts')
  await suggest.getByRole('spinbutton').fill('3')
  await suggest.getByRole('button', { name: 'Suggest' }).click()
  await expect(go).toHaveText(/Split into 3 episodes$/)

  const list = page.getByRole('list', { name: 'Episodes' })
  await list.getByLabel('Name of episode 1').fill('နန်းတော် တံခါးဝ')
  await list.getByLabel('Name of episode 3').fill('ကျုံးဘေး ညနေခင်း')

  //: The cut before the second episode, from its row: the first two become one, and the third
  //: keeps its name as it moves up to second.
  await list.locator('li').nth(1).getByRole('button', { name: /^Remove the cut before/ }).click()
  await expect(go).toHaveText(/Split into 2 episodes$/)
  await expect(list.getByLabel('Name of episode 1')).toHaveValue('နန်းတော် တံခါးဝ')
  await expect(list.getByLabel('Name of episode 2')).toHaveValue('ကျုံးဘေး ညနေခင်း')

  //: The first episode has no cut before it to remove.
  await expect(list.locator('li').first().getByRole('button', { name: /^Remove the cut/ })).toHaveCount(0)

  //: The last cut, focused on the timeline and deleted from the keyboard: one episode, the
  //: first one's name kept.
  await page.locator('.sp-cut').focus()
  await page.keyboard.press('Delete')
  await expect(go).toHaveText(/Split into 1 episode$/)
  await expect(page.locator('.sp-cut')).toHaveCount(0)
  await expect(list.getByLabel('Name of episode 1')).toHaveValue('နန်းတော် တံခါးဝ')
})

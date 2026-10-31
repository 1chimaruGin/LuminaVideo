/**
 * Adding a voice to a subtitled video, and taking it away again. The screen tests have no
 * speech engine, so nothing is spoken: what is tested is the lane the video is in — the voice
 * tools appearing, Export waiting for a voice, both kept across a reload — and going back to
 * subtitles with the words untouched.
 */
import { expect, test } from '@playwright/test'

import { BURMESE, signUp, subtitled } from './helpers'

test('a voice added to a subtitled video holds the export until one is chosen, and comes off again', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const voicePanel = page.getByRole('region', { name: 'Voice' })
  const exportButton = page.locator('.ed2-export')

  await page.goto(`/#/p/${id}/captions`)
  await expect(page.getByText(BURMESE[1]!, { exact: true }).first()).toBeVisible()
  await expect(exportButton).toBeEnabled()

  await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Voice' }).click()
  await voicePanel.getByRole('button', { name: '+ Add voice' }).click()

  //: A dub now: its steps say so, and it exports the voice it speaks — so not before there is one.
  await expect(page.getByRole('navigation', { name: 'Steps' }).getByRole('button', { name: /Voice/ })).toBeVisible()
  await expect(voicePanel.getByText('Pick a voice, then generate it from your subtitles.')).toBeVisible()
  await expect(exportButton).toBeDisabled()
  await expect(exportButton).toHaveText('Choose a voice first')

  //: The lane is the project's, not the page's.
  await page.reload()
  await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Voice' }).click()
  await expect(voicePanel.getByRole('button', { name: 'Remove voice' })).toBeVisible()

  await voicePanel.getByRole('button', { name: 'Remove voice' }).click()
  await expect(voicePanel.getByRole('button', { name: '+ Add voice' })).toBeVisible()
  await expect(exportButton).toBeEnabled()
  for (const line of BURMESE) {
    await expect(page.getByText(line, { exact: true }).first()).toBeVisible()
  }
})

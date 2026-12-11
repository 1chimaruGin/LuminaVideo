/**
 * A series' title card, typed once: a text layer saved as a title from the editor, and put on
 * the next episode in one press — its words, look and place as saved — instead of typed again.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

type Layer = { text: string | null; style?: string; size?: number }
type Project = { texts?: { layers?: Layer[] } }
type Channel = { identity?: { titles?: { name: string; layer: Layer }[] } }

//: "Beloved wife | drama series": the show's title card, the same on every episode.
const CARD = 'ချစ်ဇနီး | ဇာတ်လမ်းတွဲ'

test('a title saved once is put on the next episode in one press', async ({ page }) => {
  const { token } = await signUp(page)
  const first = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const channel = async () => (await (await ctx.get('/channel')).json()) as Channel
  const project = async (pid: string) => (await (await ctx.get(`/projects/${pid}`)).json()) as Project
  const textPanel = async (pid: string) => {
    await page.goto(`/#/p/${pid}/captions`)
    await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Text' }).click()
    return page.getByRole('region', { name: 'Text on the video' })
  }

  //: Typed and given its look once, on the first episode.
  let texts = await textPanel(first)
  await texts.getByRole('button', { name: '+ Add text' }).click()
  await texts.locator('textarea').first().fill(CARD)
  await texts.getByRole('button', { name: 'Save as a title' }).click()
  await texts.getByRole('textbox', { name: 'Name of the saved title' }).fill('Drama title')
  await texts.getByRole('button', { name: 'Save', exact: true }).click()
  await expect
    .poll(async () => (await channel()).identity?.titles?.map((t) => [t.name, t.layer.text]), {
      message: 'the title is saved',
    })
    .toEqual([['Drama title', CARD]])

  //: The next episode starts with nothing on it — the title is put there, not pushed.
  const next = await subtitled(token)
  expect((await project(next)).texts?.layers ?? []).toEqual([])
  texts = await textPanel(next)
  //: Kept in a dropdown, so the panel does not grow with every title saved.
  await expect(texts.getByRole('group', { name: 'Saved titles' })).toHaveCount(0)
  await texts.getByRole('button', { name: /^Saved titles · 1/ }).click()
  await texts.getByRole('group', { name: 'Saved titles' }).getByRole('button', { name: /^Drama title/ }).click()
  await expect(texts.getByRole('group', { name: 'Saved titles' })).toHaveCount(0)
  await expect
    .poll(async () => (await project(next)).texts?.layers?.map((l) => l.text), {
      message: 'put on in one press, nothing typed',
    })
    .toEqual([CARD])
  await expect(page.locator('.ed-video').getByText(CARD).first()).toBeVisible()
  await ctx.dispose()
})

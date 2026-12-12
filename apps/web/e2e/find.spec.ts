/**
 * Find and replace in the editor: Replace changes one match at a time — the current one, in
 * the line on screen, named in the bar, the rest of its line left as it is — and goes on to
 * the next; Replace all changes every one.
 */
import { expect, request, test } from '@playwright/test'

import { API, BURMESE, signUp, subtitled } from './helpers'

type Scene = { index: number; caption: string | null; script_line: string }

//: "Market" written ဈေး in three of the four lines — twice in the second — and the spelling
//: many prefer, စျေး, to put in its place.
const LINES = [...BURMESE, 'မနက်ဖြန် ဈေးမှာ ပြန်တွေ့ကြမယ်နော်။']
const OLD = 'ဈေး'
const NEW = 'စျေး'

test('Replace changes one match at a time, and Replace all every one', async ({ page }) => {
  const { token } = await signUp(page)
  const id = await subtitled(token, LINES)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  //: How many times each line has the old spelling, and the new.
  const counts = async () => {
    const plan = (await (await ctx.get(`/projects/${id}/plan`)).json()) as { scenes: Scene[] }
    return [...plan.scenes]
      .sort((a, b) => a.index - b.index)
      .map((s) => {
        const text = s.caption ?? s.script_line
        return [text.split(OLD).length - 1, text.split(NEW).length - 1]
      })
  }

  await page.goto(`/#/p/${id}/captions`)
  await page.getByRole('button', { name: 'Find and replace' }).click()
  const bar = page.getByRole('search')
  await bar.getByRole('textbox', { name: 'Find' }).fill(OLD)
  await bar.getByRole('textbox', { name: 'Replace with' }).fill(NEW)
  await expect(bar.getByText('1 / 4')).toBeVisible()
  const replace = bar.getByRole('button', { name: 'Replace', exact: true })
  const where = bar.locator('.ed-find-where')
  //: A line made the one on screen, by its time in the list.
  const goTo = (n: number) => page.locator('.ed2-words .ed-cue').nth(n - 1).locator('.ed-n').click()

  //: The line chosen in the list is the active one: its match is current, and named.
  await goTo(4)
  await expect(bar.getByText('4 / 4')).toBeVisible()
  await expect(where).toContainText('Line 4')
  await expect(where.locator('mark')).toHaveText(OLD)
  await replace.click()
  await expect
    .poll(counts, { message: 'only the active line' })
    .toEqual([
      [1, 0],
      [2, 0],
      [0, 0],
      [0, 1],
    ])

  //: In the second line, one press changes its first match and leaves its second.
  await goTo(2)
  await expect(bar.getByText('2 / 3')).toBeVisible()
  await expect(where).toContainText('Line 2')
  await replace.click()
  await expect
    .poll(counts, { message: 'one match, in the second line' })
    .toEqual([
      [1, 0],
      [1, 1],
      [0, 0],
      [0, 1],
    ])
  //: The next press, on the same line's second match, keeps the first one changed.
  await expect(bar.getByText('2 / 2')).toBeVisible()
  await expect(where).toContainText('Line 2')
  await replace.click()
  await expect
    .poll(counts, { message: 'both of the second line, one press each' })
    .toEqual([
      [1, 0],
      [0, 2],
      [0, 0],
      [0, 1],
    ])

  await bar.getByRole('button', { name: 'Replace all' }).click()
  await expect
    .poll(counts, { message: 'every line' })
    .toEqual([
      [0, 1],
      [0, 2],
      [0, 0],
      [0, 1],
    ])
  await ctx.dispose()
})

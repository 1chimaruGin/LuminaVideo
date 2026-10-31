/**
 * The inspector's timing: − and + on a line's In and Out, pressed faster than a save comes back.
 *
 * A retime is not optimistic — the line's times change once the plan is fetched again — so
 * quick presses are where this broke: an earlier start moved the preview to a moment the saved
 * line did not cover yet, the inspector went to the line before, and the next press retimed
 * that one; and a step on Out sent In as last saved, undoing the step on it still in flight.
 */
import { expect, request, test } from '@playwright/test'

import { API, BURMESE, signUp, subtitled } from './helpers'

type Scene = { index: number; source_start_ms: number | null; duration_ms: number }

test('quick presses on In and Out move only the line in the inspector, and every press counts', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const times = async () => {
    const plan = (await (await ctx.get(`/projects/${id}/plan`)).json()) as { scenes: Scene[] }
    return [...plan.scenes]
      .sort((a, b) => a.index - b.index)
      .map((s) => [s.source_start_ms, (s.source_start_ms ?? 0) + s.duration_ms])
  }

  await page.goto(`/#/p/${id}/captions`)
  //: Choosing the second line in the list puts the preview, and so the inspector, on it.
  await page.getByText(BURMESE[1]!, { exact: true }).first().click()
  await expect(page.getByRole('button', { name: 'Line 2 starts earlier', exact: true })).toBeVisible()

  //: Faster than a save can come back: each press its own task, as a real click is, so the
  //: screen has drawn the last one, but with no wait for the server between them. Each press
  //: finds its button by name, so a press that finds the inspector on another line fails here
  //: rather than retiming that line.
  await page.evaluate(async () => {
    const press = async (label: string) => {
      const b = document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)
      if (!b) throw new Error(`no "${label}" button: the inspector left the line`)
      b.click()
      await new Promise((r) => setTimeout(r, 0))
    }
    await press('Line 2 starts earlier')
    await press('Line 2 starts earlier')
    await press('Line 2 ends later')
  })

  //: The subtitle file has the lines at 1–3 s, 4–6 s and 7–9 s.
  await expect
    .poll(times, { message: 'two tenths earlier in, a tenth later out, the others untouched' })
    .toEqual([
      [1000, 3000],
      [3800, 6100],
      [7000, 9000],
    ])
  await expect(page.getByRole('button', { name: 'Line 2 starts earlier', exact: true })).toBeVisible()

  //: Undo puts a step back to the times it was saved at, and Redo puts it back again.
  await page.getByRole('button', { name: 'Line 2 ends later', exact: true }).click()
  await expect.poll(times).toEqual([[1000, 3000], [3800, 6200], [7000, 9000]])
  await page.getByRole('button', { name: 'Undo', exact: true }).first().click()
  await expect.poll(times, { message: 'Undo put the end back' }).toEqual([[1000, 3000], [3800, 6100], [7000, 9000]])
  await page.getByRole('button', { name: 'Redo', exact: true }).first().click()
  await expect.poll(times, { message: 'Redo moved it again' }).toEqual([[1000, 3000], [3800, 6200], [7000, 9000]])
  await ctx.dispose()
})

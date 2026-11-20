/**
 * Combining videos: two episodes of a split and a clip from the device, put in order, the clip
 * trimmed on the preview's lane, joined into one video on the render pool; opened again,
 * reordered by dragging and combined again as the same video; and made into a subtitle like
 * any upload — the form opens with the combined video already chosen.
 */
import { expect, request, test } from '@playwright/test'

import { API, CLIP, signUp, splitting } from './helpers'

test('episodes and a clip from the device are combined, in order, and made into a subtitle', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const split = await splitting(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  //: Two episodes, cut: what a creator has after splitting a long drama.
  const cuts = await ctx.put(`/splits/${split}/episodes`, {
    data: { cuts: [18_000], names: ['ဒုတိယပိုင်း', 'တတိယပိုင်း'] },
  })
  expect(cuts.status(), await cuts.text()).toBe(200)
  expect((await ctx.post(`/splits/${split}/cut`)).status()).toBe(202)
  await expect
    .poll(async () => ((await (await ctx.get(`/splits/${split}`)).json()) as { state: string }).state, {
      message: 'the episodes are cut',
      timeout: 60_000,
    })
    .toBe('done')

  await page.goto('/#/combine')
  const shelf = page.getByRole('region', { name: 'Your videos' })
  const order = page.getByRole('region', { name: 'The order they play in' })
  const combine = order.getByRole('button', { name: 'Combine', exact: true })

  //: Both episodes, from the shelf: one is not enough to combine.
  await shelf.getByRole('button', { name: /^Add ရန်ကုန်ဇာတ်လမ်း · ဒုတိယပိုင်း/ }).click()
  await expect(combine).toBeDisabled()
  await shelf.getByRole('button', { name: /^Add ရန်ကုန်ဇာတ်လမ်း · တတိယပိုင်း/ }).click()
  await expect(combine).toBeEnabled()

  //: A clip from the device, uploaded and added to the end — then moved to the front.
  await order.locator('input[type="file"]').setInputFiles(CLIP)
  const names = order.getByRole('textbox', { name: /^Name of video / })
  await expect(names).toHaveCount(3)
  await expect(names.nth(2)).toHaveValue('clip')
  await order.getByRole('button', { name: 'Move clip earlier' }).click()
  await order.getByRole('button', { name: 'Move clip earlier' }).click()
  await expect(names.nth(0)).toHaveValue('clip')

  //: The preview's lane: the first part trimmed from its start — dragged, then a second off it
  //: from the keyboard — and the order says so.
  const preview = page.getByRole('region', { name: 'Preview' })
  await expect(preview.locator('.cx-block')).toHaveCount(3)
  //: The picture fits its box whole, letterboxed — not as tall as its width makes it, with the
  //: box cutting off its top and bottom.
  const screen = await preview.locator('.cx-screen').boundingBox()
  const shown = await preview.locator('video').boundingBox()
  expect(shown!.height).toBeLessThanOrEqual(screen!.height + 1)
  expect(shown!.y).toBeGreaterThanOrEqual(screen!.y - 1)
  const start = preview.getByRole('slider', { name: 'Start of clip' })
  await preview.locator('.cx-block').first().click()
  const edge = await start.boundingBox()
  const lane = await preview.locator('.cx-lane').boundingBox()
  await page.mouse.move(edge!.x + 2, edge!.y + edge!.height / 2)
  await page.mouse.down()
  await page.mouse.move(edge!.x + 2 + lane!.width * 0.03, edge!.y + edge!.height / 2, { steps: 5 })
  await page.mouse.up()
  await expect(start).not.toHaveAttribute('aria-valuenow', '0')
  const dragged = Number(await start.getAttribute('aria-valuenow'))
  await start.focus()
  await page.keyboard.press('Shift+ArrowRight')
  await expect(start).toHaveAttribute('aria-valuenow', String(dragged + 1_000))
  await expect(order.getByText(/trimmed to/)).toBeVisible()

  await order.getByRole('textbox', { name: 'Name of the combined video' }).fill('ရန်ကုန် အစအဆုံး')
  await combine.click()

  //: Joined on the render pool, then ready to make into a task.
  await expect(page.getByRole('heading', { name: 'ရန်ကုန် အစအဆုံး' })).toBeVisible()
  const make = page.getByRole('button', { name: 'Make into…' })
  await expect(make).toBeVisible({ timeout: 90_000 })
  const made = page.getByRole('region', { name: 'Made from' })
  await expect(made.getByText('clip', { exact: true })).toBeVisible()
  //: Made as trimmed: the clip says which stretch of it was kept.
  await expect(made.locator('li').first()).toContainText(/\d:\d\d–\d:\d\d of \d:\d\d/)

  //: Opened again with what it was made of, its order changed by dragging, combined again —
  //: the same video, made in the new order.
  const page1 = page.url()
  await page.getByRole('button', { name: 'Edit and combine again' }).click()
  const editing = page.getByRole('region', { name: 'The order they play in' })
  const rows = editing.locator('li.cx-item')
  await expect(editing.getByRole('textbox', { name: /^Name of video / })).toHaveCount(3)
  await expect(editing.getByRole('textbox', { name: 'Name of video 1' })).toHaveValue('clip')
  const last = await rows.nth(2).boundingBox()
  await rows.nth(0).dragTo(rows.nth(2), {
    targetPosition: { x: 40, y: (last?.height ?? 40) - 4 },
  })
  await expect(editing.getByRole('textbox', { name: 'Name of video 3' })).toHaveValue('clip')
  await editing.getByRole('button', { name: 'Combine again' }).click()
  await expect(make).toBeVisible({ timeout: 90_000 })
  expect(page.url()).toBe(page1)
  await expect(made.locator('li').last()).toContainText('clip')

  await make.click()
  await page.getByRole('menuitem', { name: 'Subtitle' }).click()
  await expect(page.getByText(/Already uploaded/)).toBeVisible()
  await ctx.dispose()
})

/**
 * Framing: where the footage sits in the shape being exported, from the Background panel and
 * by hand on the picture — Fill and Fit, the blurred background, dragging the picture and
 * scrolling over it to zoom — each saved for that shape and still there after a reload.
 */
import { expect, request, test } from '@playwright/test'

import { API, signUp, subtitled } from './helpers'

type Framing = { x: number; y: number; zoom: number; background: string; flip?: boolean }

test('Fill, Fit, the blurred background, a drag and a scroll are each saved for the shape', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  const saved = async () => {
    const project = (await (await ctx.get(`/projects/${id}`)).json()) as {
      framing?: Record<string, Framing>
    }
    return project.framing?.['9:16'] ?? null
  }

  await page.goto(`/#/p/${id}/captions`)
  //: The clip is 16:9; in a 9:16 frame there is room around it for a background.
  await page.getByRole('button', { name: /^Shape:/ }).click()
  await page.getByRole('menuitemradio', { name: /^9:16/ }).click()
  await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Background' }).click()
  const panel = page.getByRole('region', { name: 'Background' })
  await expect(panel.getByRole('radio', { name: 'Fill' })).toBeVisible()

  //: Fill covers the frame: a 16:9 picture in 9:16 is zoomed by (16/9) / (9/16), about 3.2.
  await panel.getByRole('radio', { name: 'Fill' }).click()
  await expect(panel.getByRole('radio', { name: 'Fill' })).toHaveAttribute('aria-checked', 'true')
  await expect.poll(async () => (await saved())?.zoom ?? 0, { message: 'Fill is saved' }).toBeGreaterThan(3)

  await panel.getByRole('radio', { name: 'Fit' }).click()
  await panel.getByRole('tab', { name: 'Blur' }).click()
  await expect
    .poll(async () => {
      const f = await saved()
      return f && [f.zoom, f.background]
    }, { message: 'Fit with a blurred background is saved' })
    .toEqual([1, 'blur'])

  //: Mirrored: saved, and the picture and its backdrop turned on screen — nothing else.
  await panel.getByRole('radio', { name: 'Mirrored' }).click()
  await expect.poll(async () => (await saved())?.flip ?? false, { message: 'the mirror is saved' }).toBe(true)
  await expect(page.locator('.ed-video video')).toHaveCSS('transform', 'matrix(-1, 0, 0, 1, 0, 0)')
  await expect(page.locator('.ed-backdrop')).toHaveCSS('transform', 'matrix(-1, 0, 0, 1, 0, 0)')

  //: Fitted, the picture spans the frame's width, so a drag moves it only up and down.
  const picture = page.locator('[data-framing]').first()
  const box = (await picture.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2 + 15, { steps: 5 })
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2 + 40, { steps: 5 })
  await page.mouse.up()
  await expect
    .poll(async () => {
      const f = await saved()
      return f ? { x: f.x, below: f.y > 0.5 } : null
    }, { message: 'the drag moved the picture down, and not across' })
    .toEqual({ x: 0.5, below: true })

  //: Scrolling over the picture zooms it in.
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.wheel(0, -200)
  await expect.poll(async () => (await saved())?.zoom ?? 0, { message: 'the scroll zoomed in' }).toBeGreaterThan(1)
  const zoom = (await saved())!.zoom

  //: Looking closer magnifies the preview, not the export: the framing stays as it was.
  await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  await expect(page.getByText('150%', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Zoom out', exact: true }).click()
  await expect(page.getByText('125%', { exact: true })).toBeVisible()
  expect((await saved())!.zoom).toBe(zoom)

  await page.reload()
  await page.getByRole('navigation', { name: 'Panels' }).getByRole('button', { name: 'Background' }).click()
  await expect(page.getByRole('region', { name: 'Background' }).getByRole('tab', { name: 'Blur' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(page.getByRole('slider', { name: 'Zoom the picture' })).toHaveValue(String(zoom))
  await ctx.dispose()
})

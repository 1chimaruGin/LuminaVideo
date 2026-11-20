/**
 * Export made in this browser: the server draws the captions and mixes the sound, the browser
 * makes the picture from the description and saves the file — nothing encoded on the server.
 * Each test makes the same video on the server too, and holds the two frame by frame.
 *
 * In Chrome itself, not the bundled Chromium: that one has no H.264, and an upload is H.264.
 */
import { execFileSync, spawnSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'

import { expect, request, test, type APIRequestContext, type Page } from '@playwright/test'

import { API, BURMESE, RUN_DIR, signUp, subtitled } from './helpers'

test.use({ channel: 'chrome' })

type Probe = {
  streams: { codec_type: string; codec_name: string; width?: number; height?: number }[]
  format: { duration: string }
}

const probe = (path: string) =>
  JSON.parse(
    execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'stream=codec_type,codec_name,width,height', '-show_entries', 'format=duration', '-of', 'json', path]).toString(),
  ) as Probe

/** Export the open project in this browser, through the Export panel, and keep the file. */
async function exportHere(page: Page, id: string, name: string): Promise<string> {
  await page.goto(`/#/p/${id}/captions`)
  await expect(page.getByText(BURMESE[0]!, { exact: true }).first()).toBeVisible()
  await page.locator('.ed2-export').click()
  const dialog = page.getByRole('dialog', { name: 'Export' })
  await dialog.getByRole('radiogroup', { name: 'Where' }).getByRole('radio', { name: 'This browser' }).click()
  const download = page.waitForEvent('download', { timeout: 180_000 })
  await dialog.getByRole('button', { name: 'Export · free' }).click()
  const path = `${RUN_DIR}/${name}-here.mp4`
  await (await download).saveAs(path)
  await expect(dialog.getByText('Saved to your downloads.')).toBeVisible()
  //: Stays in the editor: nothing to fetch from the delivery page.
  await expect(page).toHaveURL(new RegExp(`#/p/${id}/captions$`))
  return path
}

/** The same project made on the server, in the shape the editor exported. */
async function exportOnServer(ctx: APIRequestContext, id: string, name: string): Promise<string> {
  const plan = (await (await ctx.get(`/projects/${id}/plan`)).json()) as { edit_shape?: string | null }
  const [made] = (await (await ctx.post(`/renders/project/${id}`, { data: { aspects: [plan.edit_shape ?? 'original'] } })).json()) as { id: string }[]
  let asset: string | null = null
  await expect
    .poll(
      async () => {
        const r = (await (await ctx.get(`/renders/${made!.id}`)).json()) as { status: string; asset_id: string | null }
        asset = r.asset_id
        return r.status
      },
      { timeout: 120_000, message: 'the server makes the same video' },
    )
    .toBe('ready')
  const path = `${RUN_DIR}/${name}-server.mp4`
  writeFileSync(path, await (await ctx.get(`/assets/${asset}`)).body())
  return path
}

/**
 * The two held side by side at `moments`, as a player shows them. Not plane by plane over the
 * whole file: Chrome reads an unlabelled upload as BT.709 and the server keeps its numbers as
 * they are, so the two store one colour differently, and the server's frames are stamped a
 * frame later — both of which a frame-by-frame score counts as difference, and neither of
 * which anyone watching sees. Two encoders on one picture land above 30 dB; a wrong frame, a
 * misplaced caption or a missing mark falls far below it (12 and 20 dB, measured).
 */
function compare(
  here: string,
  server: string,
  moments: string[],
  { least = 30, crop, what = 'frame' }: { least?: number; crop?: string; what?: string } = {},
): void {
  const cut = crop ? `,crop=${crop}` : ''
  for (const at of moments) {
    const psnr = spawnSync(
      'ffmpeg',
      [
        '-ss', at, '-i', here,
        '-ss', at, '-i', server,
        '-lavfi',
        `[0:v]trim=end_frame=1,setpts=0,scale=out_range=pc,format=gbrp${cut}[a];` +
          `[1:v]trim=end_frame=1,setpts=0,scale=in_color_matrix=bt709:in_range=tv:out_range=pc,format=gbrp${cut}[b];` +
          '[a][b]psnr',
        '-f', 'null', '-',
      ],
      { encoding: 'utf8' },
    )
    const db = Number(/average:([0-9.]+)/.exec(psnr.stderr)?.[1])
    console.log(`at ${at} s, the browser's ${what} against the server's: ${db} dB`)
    expect(db, `the ${what} at ${at} s`).toBeGreaterThan(least)
  }
}

test('Export in this browser makes the video here and saves it', async ({ page }) => {
  test.setTimeout(240_000)
  const { token } = await signUp(page)
  const id = await subtitled(token)

  const here = await exportHere(page, id, 'plain')
  const file = probe(here)
  const video = file.streams.find((s) => s.codec_type === 'video')
  expect(video?.codec_name).toBe('h264')
  expect(file.streams.find((s) => s.codec_type === 'audio')?.codec_name).toBe('aac')
  //: The test clip is small: at the 720 floor, in the editor's shape.
  expect(Math.min(video!.width!, video!.height!)).toBe(720)
  expect(Number(file.format.duration)).toBeGreaterThan(5)

  const ctx = await request.newContext({ baseURL: API, extraHTTPHeaders: { Authorization: `Bearer ${token}` } })
  compare(here, await exportOnServer(ctx, id, 'plain'), ['0.5', '3', '5', '8', '11'])
})

test('A blurred region, a title, a sticker and the cover are drawn here as the server draws them', async ({ page }) => {
  test.setTimeout(240_000)
  const { token } = await signUp(page)
  const id = await subtitled(token)
  const ctx = await request.newContext({ baseURL: API, extraHTTPHeaders: { Authorization: `Bearer ${token}` } })
  const put = async (path: string, data: object) => {
    const r = await ctx.put(`/projects/${id}/${path}`, { data })
    expect(r.ok(), await r.text()).toBe(true)
  }
  //: An oval over the top left, from 1 s to 6 s of the upload.
  await put('blurs', { regions: [{ id: 'b1', shape: 'ellipse', x: 0.05, y: 0.05, w: 0.35, h: 0.3, strength: 60, start_ms: 1000, end_ms: 6000 }] })
  await put('texts', { layers: [{ id: 't1', text: 'ရန်ကုန်ဈေး PART 7', at: { original: { x: 0.5, y: 0.12 } } }] })
  //: Played once from 2 s and then held, to 9 s.
  await put('stickers', { layers: [{ id: 's1', sticker: 'subscribe/3d-box', at: { original: { x: 0.75, y: 0.75 } }, start_ms: 2000, end_ms: 9000, loop: false }] })
  await put('caption-cover', { cover: 'medium' })

  const here = await exportHere(page, id, 'drawn')
  const server = await exportOnServer(ctx, id, 'drawn')
  //: Inside the blur (1.5, 4), the sticker playing (2.5, 4) and held (7), the title and the
  //: cover throughout. 27 dB, not 30: the server blurs in YUV and a canvas in RGB, and over
  //: fully saturated bars the two mixes differ by a few levels — measured 29.1 to 30.8 here.
  //: Missing the title and cover, or the sticker and blur, falls to 19 or 20.
  compare(here, server, ['0.5', '1.5', '2.5', '4', '7', '10'], { least: 27 })
  //: A sticker is a corner of the frame, so its own box is held too: 27 to 30 dB drawn, 9 to
  //: 14 with no sticker in it.
  const rows = (await (await ctx.get(`/renders/project/${id}`)).json()) as { id: string; target: string }[]
  const made = rows.find((r) => r.target === 'browser')!
  const plan = (await (await ctx.get(`/renders/${made.id}/plan`)).json()) as {
    stickers: { x: number; y: number; w: number; h: number }[]
  }
  const s = plan.stickers[0]!
  compare(here, server, ['2.5', '4', '7'], { least: 25, crop: `${s.w}:${s.h}:${s.x}:${s.y}`, what: 'sticker' })
})

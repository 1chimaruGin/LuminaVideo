/**
 * Export made in this browser: the server draws the captions and mixes the sound, the browser
 * makes the picture from the description and saves the file — nothing encoded on the server.
 *
 * In Chrome itself, not the bundled Chromium: that one has no H.264, and an upload is H.264.
 */
import { execFileSync, spawnSync } from 'node:child_process'

import { writeFileSync } from 'node:fs'

import { expect, request, test } from '@playwright/test'

import { API, BURMESE, RUN_DIR, signUp, subtitled } from './helpers'

test.use({ channel: 'chrome' })

test('Export in this browser makes the video here and saves it', async ({ page }) => {
  test.setTimeout(240_000)
  const { token } = await signUp(page)
  const id = await subtitled(token)

  await page.goto(`/#/p/${id}/captions`)
  await expect(page.getByText(BURMESE[0]!, { exact: true }).first()).toBeVisible()
  await page.locator('.ed2-export').click()
  const dialog = page.getByRole('dialog', { name: 'Export' })
  await dialog.getByRole('radiogroup', { name: 'Where' }).getByRole('radio', { name: 'This browser' }).click()
  await expect(dialog.getByRole('button', { name: 'Export · free' })).toBeVisible()

  const download = page.waitForEvent('download', { timeout: 180_000 })
  await dialog.getByRole('button', { name: 'Export · free' }).click()
  const file = await download
  const path = `${RUN_DIR}/export-here.mp4`
  await file.saveAs(path)
  await expect(dialog.getByText('Saved to your downloads.')).toBeVisible()
  //: Stays in the editor: nothing to fetch from the delivery page.
  await expect(page).toHaveURL(new RegExp(`#/p/${id}/captions$`))

  const probe = JSON.parse(
    execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'stream=codec_type,codec_name,width,height', '-show_entries', 'format=duration', '-of', 'json', path]).toString(),
  ) as { streams: { codec_type: string; codec_name: string; width?: number; height?: number }[]; format: { duration: string } }
  const video = probe.streams.find((s) => s.codec_type === 'video')
  const audio = probe.streams.find((s) => s.codec_type === 'audio')
  expect(video?.codec_name).toBe('h264')
  expect(audio?.codec_name).toBe('aac')
  //: The test clip is small: at the 720 floor, in the editor's shape.
  expect(Math.min(video!.width!, video!.height!)).toBe(720)
  expect(Number(probe.format.duration)).toBeGreaterThan(5)

  //: The same video made on the server, to hold the two side by side: the same frame, the
  //: captions and the mark in the same places — what is left is two encoders' noise.
  const ctx = await request.newContext({ baseURL: API, extraHTTPHeaders: { Authorization: `Bearer ${token}` } })
  //: The shape the editor exported in, which is the one it is on.
  const plan = (await (await ctx.get(`/projects/${id}/plan`)).json()) as { edit_shape?: string | null }
  const aspect = plan.edit_shape ?? 'original'
  const [made] = (await (await ctx.post(`/renders/project/${id}`, { data: { aspects: [aspect] } })).json()) as { id: string }[]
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
  const server = `${RUN_DIR}/export-server.mp4`
  writeFileSync(server, await (await ctx.get(`/assets/${asset}`)).body())
  //: Compared as a player shows them, at the same moments. Not plane by plane over the whole
  //: file: Chrome reads an unlabelled upload as BT.709 and the server keeps its numbers as they
  //: are, so the two store one colour differently, and the server's frames are stamped a frame
  //: later — both of which a frame-by-frame score counts as difference, and neither of which
  //: anyone watching sees. Two encoders on one picture land above 30 dB; a wrong frame, a
  //: misplaced caption or a missing mark falls far below it.
  for (const at of ['0.5', '3', '5', '8', '11']) {
    const psnr = spawnSync(
      'ffmpeg',
      [
        '-ss', at, '-i', path,
        '-ss', at, '-i', server,
        '-lavfi',
        '[0:v]trim=end_frame=1,setpts=0,scale=out_range=pc,format=gbrp[a];' +
          '[1:v]trim=end_frame=1,setpts=0,scale=in_color_matrix=bt709:in_range=tv:out_range=pc,format=gbrp[b];' +
          '[a][b]psnr',
        '-f', 'null', '-',
      ],
      { encoding: 'utf8' },
    )
    const db = Number(/average:([0-9.]+)/.exec(psnr.stderr)?.[1])
    console.log(`at ${at} s, the browser's frame against the server's: ${db} dB`)
    expect(db, `the frame at ${at} s`).toBeGreaterThan(30)
  }
})

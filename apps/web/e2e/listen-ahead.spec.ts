/**
 * Listening before the video is up: a Subtitle's video is chosen in the form, and the browser
 * sends its sound first — a 16 kHz WAV it takes out itself — so the project starts from that
 * while the video is still uploading, and attaches the video once it is. And a project whose
 * video never arrived (the tab closed) takes it again from its own page.
 *
 * The screen tests have no speech engine, so what is heard is not what is tested here: only
 * that the sound goes first, the project is made from it, and the video joins it after.
 */
import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'

import { expect, request, test } from '@playwright/test'

import { API, CLIP, RUN_DIR, signUp } from './helpers'

test('a Subtitle starts from the video’s sound, and the video is attached once it is up', async ({
  page,
}) => {
  const { token } = await signUp(page)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })

  //: The one answer changed: this server has no speech engine, so the form would ask for a
  //: subtitle file instead — and with one, there is nothing to listen to and no sound to send.
  //: Everything this test is about happens before an engine would be needed.
  await page.route(`${API}/projects/languages`, async (route) => {
    const answer = await route.fetch()
    const langs = (await answer.json()) as { can_listen: boolean }[]
    await route.fulfill({ response: answer, json: langs.map((l) => ({ ...l, can_listen: true })) })
  })
  await page.goto('/#/home')
  await page.getByRole('button', { name: 'Skip for now' }).click()
  await page.getByRole('listitem').filter({ hasText: 'Captions, any language' }).click()
  await page.locator('.tk-sheet input[type="file"]').first().setInputFiles(CLIP)

  const created = page.waitForRequest(
    (r) => r.method() === 'POST' && new URL(r.url()).pathname === '/projects',
  )
  const attached = page.waitForRequest(
    (r) => r.method() === 'PUT' && /\/projects\/[^/]+\/source$/.test(new URL(r.url()).pathname),
  )
  await page.locator('.tk-sheet footer .ui-go').click()

  //: Made from the sound alone: no video named, the sound the browser took out in its place.
  const body = (await created).postDataJSON() as {
    source_asset_id: string | null
    listen_asset_id: string | null
  }
  expect(body.source_asset_id).toBeNull()
  expect(body.listen_asset_id).toBeTruthy()

  //: Then the video, once it is up, onto the project that is already listening.
  const path = new URL((await attached).url()).pathname
  const id = path.split('/')[2]!
  await expect
    .poll(
      async () =>
        ((await (await ctx.get(`/projects/${id}`)).json()) as { source_asset_id: string | null })
          .source_asset_id,
      { message: 'the video is attached' },
    )
    .toBeTruthy()
  await expect(page.getByRole('status', { name: 'The video' })).toHaveCount(0)
  await ctx.dispose()
})

test('a project whose video never arrived takes it again from its page', async ({ page }) => {
  const { token } = await signUp(page)
  const ctx = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
  //: The clip's sound as the browser would send it: 16 kHz, one channel, 16-bit.
  const wav = `${RUN_DIR}/clip-16k.wav`
  if (!existsSync(wav)) {
    execFileSync('ffmpeg', [
      ...['-y', '-loglevel', 'error', '-i', CLIP],
      ...['-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', wav],
    ])
  }
  const up = await ctx.post('/uploads', {
    multipart: {
      file: { name: 'ရန်ကုန်ဈေး.wav', mimeType: 'audio/wav', buffer: readFileSync(wav) },
    },
  })
  expect(up.status(), await up.text()).toBe(201)
  const sound = ((await up.json()) as { asset_id: string }).asset_id
  const made = await ctx.post('/projects', {
    data: {
      brief: 'ရန်ကုန်ဈေး',
      recipe: 'subtitle_only',
      language: 'my',
      source_language: 'my',
      listen_asset_id: sound,
    },
  })
  expect(made.status(), await made.text()).toBe(202)
  const id = ((await made.json()) as { id: string }).id

  //: Nothing in this tab is uploading it: the page asks for the file again.
  //: Opened afresh, as from a link: only the address's part after # changes otherwise, and the
  //: page would keep the list of projects it read before this one was made.
  await page.goto(`/#/p/${id}/recipe`)
  await page.reload()
  const notice = page.getByRole('status', { name: 'The video' })
  await expect(notice).toContainText('The video did not finish uploading')
  await notice.locator('input[type="file"]').setInputFiles(CLIP)

  await expect
    .poll(
      async () =>
        ((await (await ctx.get(`/projects/${id}`)).json()) as { source_asset_id: string | null })
          .source_asset_id,
      { message: 'the video is attached', timeout: 30_000 },
    )
    .toBeTruthy()
  await expect(notice).toHaveCount(0)
  await ctx.dispose()
})

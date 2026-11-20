/**
 * What the screen tests share: signing up through the real sign-in screen, and making a
 * project through the API with that account, the way the brief would.
 *
 * Every test signs up an account of its own, so tests share nothing and can run side by side.
 * The words are real sentences in the scripts the app is for — TECHSTACK.md: long strings and
 * non-Latin script, never lorem ipsum.
 */
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { expect, request, type APIRequestContext, type Page } from '@playwright/test'

export const API = 'http://127.0.0.1:8001'
export const RUN_DIR = fileURLToPath(new URL('./.run', import.meta.url))
export const CLIP = `${RUN_DIR}/clip.mp4`
//: 36 s with a keyframe every second: long enough to split, cut exactly where typed.
export const LONG_CLIP = `${RUN_DIR}/long.mp4`

/**
 * Burmese lines, one of them long enough to wrap on any screen. All in one language, the
 * project's own: a line in another would be translated, and the screen tests have no engine.
 */
export const BURMESE = [
  'မင်္ဂလာပါ၊ ဒီနေ့ ကျွန်တော်တို့ ရန်ကုန်မြို့ရဲ့ ဈေးတွေကို လှည့်ပတ်ကြည့်ကြမယ်။',
  'ဒီဈေးမှာ လက်ဖက်သုပ်၊ မုန့်ဟင်းခါး နဲ့ အရသာရှိတဲ့ မြန်မာ့ရိုးရာ အစားအစာတွေ အများကြီး ရှိပြီး ဈေးသည်တွေကလည်း အရမ်းဖော်ရွေကြပါတယ်။',
  'နောက်တစ်ပတ် ပြန်ဆုံကြမယ်နော်။',
]

/** The lines as a subtitle file, three seconds each. */
function srt(lines: string[]): string {
  const at = (s: number) => `00:00:${String(s).padStart(2, '0')},000`
  return lines.map((text, i) => `${i + 1}\n${at(i * 3 + 1)} --> ${at(i * 3 + 3)}\n${text}\n`).join('\n')
}

/** A new account, signed up on the sign-in screen. Leaves the page signed in. */
export async function signUp(page: Page): Promise<{ email: string; token: string }> {
  const email = `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.com`
  await page.goto('/')
  await page.getByRole('tab', { name: 'Create account' }).click()
  await page.getByLabel('Your name').fill('ကျော်ကျော် Screen Test')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill('a long enough password')
  await page.getByRole('button', { name: 'Create account' }).click()
  //: Signed in once the app holds a token — not once the button has gone, which it does the
  //: moment it is pressed ("One moment…").
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem('lumina.token')), {
      message: 'the app keeps the session',
    })
    .toBeTruthy()
  const token = await page.evaluate(() => localStorage.getItem('lumina.token'))
  return { email, token: token! }
}

async function api(token: string): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  })
}

/**
 * A subtitle project from the clip and a subtitle file of `lines`, prepared: made through the
 * API, then waited for until its preparing phase says it is ready.
 */
export async function subtitled(token: string, lines: string[] = BURMESE): Promise<string> {
  const ctx = await api(token)
  const upload = async (name: string, mimeType: string, buffer: Buffer) => {
    const r = await ctx.post('/uploads', { multipart: { file: { name, mimeType, buffer } } })
    expect(r.status(), await r.text()).toBe(201)
    return ((await r.json()) as { asset_id: string }).asset_id
  }
  const video = await upload('market.mp4', 'video/mp4', readFileSync(CLIP))
  const words = await upload('market.srt', 'text/plain', Buffer.from(srt(lines)))
  const made = await ctx.post('/projects', {
    data: {
      brief: 'ရန်ကုန်ဈေး',
      recipe: 'subtitle_only',
      language: 'my',
      source_language: 'my',
      source_asset_id: video,
      transcript_asset_id: words,
    },
  })
  return prepared(ctx, made)
}

/** A long video to split into episodes, measured and ready to place cuts on. */
export async function splitting(token: string): Promise<string> {
  const ctx = await api(token)
  const r = await ctx.post('/uploads', {
    multipart: { file: { name: 'ရန်ကုန်ဇာတ်လမ်း.mp4', mimeType: 'video/mp4', buffer: readFileSync(LONG_CLIP) } },
  })
  expect(r.status(), await r.text()).toBe(201)
  const asset = ((await r.json()) as { asset_id: string }).asset_id
  const made = await ctx.post('/splits', { data: { asset_id: asset, title: 'ရန်ကုန်ဇာတ်လမ်း' } })
  expect(made.status(), await made.text()).toBe(202)
  const id = ((await made.json()) as { id: string }).id
  await expect
    .poll(async () => ((await (await ctx.get(`/splits/${id}`)).json()) as { state: string }).state, {
      message: 'the split is measured',
      timeout: 60_000,
    })
    .toBe('ready')
  await ctx.dispose()
  return id
}

/**
 * An explainer from a brief, prepared. With no text engine — the screen tests have none — the
 * planner writes its offline outline, and the pictures come from the fake provider: a real
 * storyboard, drawn for nothing.
 */
export async function explained(token: string, brief: string): Promise<string> {
  const ctx = await api(token)
  const made = await ctx.post('/projects', {
    data: { brief, recipe: 'explainer', language: 'my' },
  })
  return prepared(ctx, made)
}

/** The project a create answered with, once its preparing phase says it is ready. */
async function prepared(
  ctx: APIRequestContext,
  made: Awaited<ReturnType<APIRequestContext['post']>>,
): Promise<string> {
  expect(made.status(), await made.text()).toBe(202)
  const id = ((await made.json()) as { id: string }).id
  await expect
    .poll(
      async () => {
        const r = await ctx.get(`/projects/${id}`)
        const phase = ((await r.json()) as { phases?: Record<string, { status: string; error?: string }> })
          .phases?.prepare
        if (phase?.status === 'failed') throw new Error(`preparing failed: ${phase.error}`)
        return phase?.status
      },
      { message: 'the project is prepared', timeout: 30_000 },
    )
    .toBe('ready')
  await ctx.dispose()
  return id
}

/**
 * The API's rows as the screens draw them: a scene as a card, a plan as script beats, how far
 * each stage has got, and where each export shape stands.
 *
 * No React here — the Studio (`live.ts`) calls these, and the tests beside this file pin them.
 */
import type { RenderOut, SceneOut } from '@lumina/client'

import { assetUrl } from '../api/client'
import { SHAPES } from './data'
import type { Beat, Scene, SceneStatus } from './data'

/** A neutral plate for a scene whose picture has not landed yet. */
const PENDING = 'linear-gradient(150deg,#1b2350,#0b0f22 72%)'


function secondsOf(ms: number): string {
  return `${(ms / 1000).toFixed(1)}s`
}

/**
 * One API scene, as the storyboard sees it.
 *
 * `media` is a CSS background-image value because that is what the card renders. A finished
 * scene shows its final asset and an unfinished one its preview — never the other way round,
 * since the final never overwrote the preview it was upgraded from.
 */
export function toScene(row: SceneOut, selected: boolean): Scene {
  const asset = row.final_asset_id ?? row.preview_asset_id
  return {
    id: row.id,
    line: row.script_line,
    //: Which language this line is actually in. A file may change language part way through,
    //: so the project's one `sourceLanguage` is only the commonest answer.
    spokenLanguage: row.spoken_language ?? null,
    caption: row.caption ?? '',
    //: The same line in the other burnt-in languages. Empty for a single-language video.
    translations: row.translations ?? {},
    time: secondsOf(row.duration_ms),
    durationMs: row.duration_ms,
    hasVoice: Boolean(row.vo_asset_id),
    voAssetId: row.vo_asset_id ?? null,
    sourceStartMs: row.source_start_ms ?? null,
    //: Which upload the line was said in — a project can join several. Null: its own.
    sourceAssetId: row.source_asset_id ?? null,
    words: row.words ?? [],
    media: asset ? `url("${assetUrl(asset)}")` : PENDING,
    //: What this beat's picture actually is. A still is drawn, a clip is played — and the
    //: asset URL says nothing either way, so the server tells us.
    pictureUrl: asset ? assetUrl(asset) : null,
    pictureIsClip: row.picture_is_clip ?? false,
    //: A scene that is footage from the start — an explainer's shot — has no still: its first
    //: picture is the clip itself, which a background image cannot show.
    stillUrl:
      row.preview_asset_id && !(row.picture_is_clip && !row.final_asset_id)
        ? assetUrl(row.preview_asset_id)
        : null,
    beforeUrl: row.before_asset_id ? assetUrl(row.before_asset_id) : null,
    magic: row.magic ?? null,
    prompt: row.prompt,
    tier: row.tier,
    pace: 1,
    emphasis: [],
    status: (row.state === 'final' ? 'final' : 'preview') satisfies SceneStatus,
    selected,
    // Both in-flight states, so the card spins for an upgrade exactly as it does for a
    // first draft. The user does not distinguish them; they are both "this one is working".
    busy: row.state === 'previewing' || row.state === 'upgrading',
    //: The picture did not finish. It was drawn as an ordinary preview with the reason
    //: dropped, so a scene that had failed looked like one still waiting for its turn.
    failed: row.state === 'failed',
    error: row.state === 'failed' ? (row.error ?? null) : null,
    loaded: Boolean(asset),
  }
}

/**
 * A plan's scenes as script beats.
 *
 * The labels follow the shape of nearly every short — first line is the hook, last is the
 * call to action, the one before it is the payoff — which is the same rule the server's
 * `split_beats` uses. Kept in step deliberately: two different answers to "which beat is
 * this" would show one label here and another in the timing panel.
 */
export function beatsOf(scenes: SceneOut[]): Beat[] {
  const n = scenes.length
  return scenes.map((row, i) => ({
    id: i + 1,
    sceneId: row.id,
    kind:
      i === 0
        ? 'hook'
        : i === 1 && n >= 4
          ? 'setup'
          : i === n - 1 && n >= 3
            ? 'cta'
            : i === n - 2 && n >= 5
              ? 'payoff'
              : 'turn',
    text: row.script_line,
  }))
}

/** The full pipeline, for before the server's answer arrives. */
/**
 * What to draw before the server has said which stages this lane runs.
 *
 * Nothing. This was Explainer's five stages, used as the fallback for every lane, so during
 * the moment before `/projects/recipes` lands a Dub project drew PLAN and PICTURE — two
 * stages it never runs — and a creator watching for progress saw a pipeline belonging to
 * someone else's video. An empty strip says "not known yet"; a wrong one says something
 * false, and says it confidently.
 */
export const DEFAULT_STAGES: readonly string[] = []

export type StageState = 'todo' | 'now' | 'done'

/** A name and the one spelling it takes in each language it has been saved for. */
export type Name = { term: string; as: Record<string, string> }

/**
 * Stage progress, read off the work itself.
 *
 * `voice` and `captions` have no per-scene flag of their own, so they are inferred from what
 * they produce — narration attaches to the scenes, and captions only exist once a render has
 * been asked for. Inferring is better than a separate counter that can drift, and honest
 * about the fact that these are whole-plan stages rather than per-scene ones.
 */
export function progressOf(
  scenes: Scene[],
  renders: RenderOut[] | undefined,
  wordsChecked: boolean,
): Record<string, StageState> {
  const withPicture = scenes.filter((x) => x.loaded).length
  const working = scenes.some((x) => x.busy)
  const rendering = (renders ?? []).some((r) => r.status !== 'ready' && r.status !== 'failed')
  const rendered = (renders ?? []).some((r) => r.status === 'ready')

  return {
    /*
     * Both already finished by the time there is anything to draw.
     *
     * A plan exists only because a file was taken in and listened to — the transcript is
     * what it was made from. They were missing from this map entirely, so the two stages a
     * subtitling creator actually waits through were the two that never lit up.
     */
    ingest: scenes.length ? 'done' : 'todo',
    transcribe: scenes.length ? 'done' : 'todo',
    //: Clip's moments are found before its plan is made, so a plan means they were found.
    analyze: scenes.length ? 'done' : 'todo',
    plan: scenes.length ? 'done' : 'todo',
    generate: working ? 'now' : withPicture && withPicture === scenes.length ? 'done' : 'todo',
    voice: scenes.some((x) => x.hasVoice) ? 'done' : working ? 'now' : 'todo',
    /*
     * In-flight beats finished.
     *
     * These asked "is any render ready" first, so the moment the 9:16 landed the strip went
     * green — while the 16:9 was still being made and the screen beside it said "rendering".
     * A stage is done when there is nothing left working on it, not when the first one lands.
     */
    /*
     * On the lanes where "Words" is a page of its own, it is done once the creator has
     * checked them and moved on — not only once a render exists. Pressing "Check the words"
     * left the step unlit while everything before it was ticked.
     */
    captions: wordsChecked ? 'done' : rendering ? 'now' : rendered ? 'done' : 'todo',
    compose: rendering ? 'now' : rendered ? 'done' : 'todo',
  }
}

/** Render status per aspect, in the shape the Deliver screen already draws. */
/**
 * Where each shape stands. `stale`: there is a file, but it was made before the latest edits
 * — the editor shows something it does not — so it is offered again rather than presented as
 * the video.
 */
export function formatsOf(
  rows: RenderOut[] | undefined,
): Record<string, 'idle' | 'working' | 'ready' | 'stale' | 'failed'> {
  //: Every shape in `SHAPES`, idle until a render says otherwise.
  const out: Record<string, 'idle' | 'working' | 'ready' | 'stale' | 'failed'> = Object.fromEntries(
    SHAPES.map((x) => [x.id, 'idle' as const]),
  )
  for (const row of rows ?? []) {
    //: Made in a browser: saved to that creator's disk, never a file here to show or offer.
    if (row.target === 'browser') continue
    // Newest first from the API, so an earlier row must not overwrite a later one.
    if ((out[row.aspect] ?? 'idle') === 'idle') {
      out[row.aspect] =
        row.status === 'ready'
          ? row.stale
            ? 'stale'
            : 'ready'
          : row.status === 'failed'
            ? 'failed'
            : 'working'
    }
  }
  return out
}

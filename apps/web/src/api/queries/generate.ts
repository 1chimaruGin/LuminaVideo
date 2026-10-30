/**
 * Generate's tools — photo, script, ad, comic, pictures, talking avatar, story, trends,
 * magic, ideas, animation, drawing, music — and the explainers.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import type {
  PlanOut,
  SceneOut,
  CreationOut,
  PhotoVideoIn,
  AdPriceOut,
  ToolAsked,
  ComicVideoIn,
  EffectIn,
  ImageIn,
  TalkingIn,
  ScriptQuoteOut,
  ShopAdIn,
  StoryIn,
  ScriptVideoIn,
  MagicIn,
  IdeaOut,
  PagesOut,
  MotionIn,
  DrawQuoteOut,
  ExplainerIn,
  ExplainerPackOut,
} from '@lumina/client'
import {
  projectsDraft,
  projectsGetPlan,
  generatePhotoVideo,
  generateAdPrice,
  generateComicPrice,
  generateComicVideo,
  generateEffect,
  generateEffectPrice,
  generateAiImage,
  generateAsk,
  generateTalkingAvatar,
  generateTalkingQuote,
  generateImagePriceOf,
  generateScriptQuote,
  generateShopAd,
  generateStoryPrice,
  generateStoryVideo,
  generateScriptVideo,
  generateMagic,
  generateMagicPrice,
  generateKeepMagic,
  generateUndoMagic,
  generateIdeas,
  generateAnimate,
  generateAnimatePrice,
  generateDraw,
  generateDrawPrice,
  generateMakeMusic,
  generateExplainer,
  generateExplainerPacks,
  generateExplainerPrice,
  generateSetMotion,
} from '@lumina/client'

import '../client'
import { API_BASE, currentToken } from '../client'
import { messageOf } from '../errors'
import type { VideoQuality } from './_shared'
import { INLINE, as, keys, WHILE_WORKING } from './_shared'
import { useSceneMutation } from './scenes'

/** Photo to video: one photo, one camera move. Answers with what is now being made. */
export function useGeneratePhoto() {
  const qc = useQueryClient()
  return useMutation({
    //: Said on the tool itself — a short balance in particular, next to the price it missed.
    meta: INLINE,
    mutationFn: async (body: PhotoVideoIn) =>
      as<CreationOut>((await generatePhotoVideo({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/**
 * One generated clip, watched until it lands.
 *
 * Its own poll rather than `usePlan`'s: a clip waiting for a worker sits in `preview_ready`,
 * which the storyboard rightly counts as settled, so that poll would stop before the clip had
 * even started. This one stops only when the scene is final or has failed.
 */
export function useCreation(projectId: string | null, sceneId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: ['creation', projectId ?? '', sceneId ?? ''],
    enabled: Boolean(projectId && sceneId),
    queryFn: async () => {
      const plan = as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      )
      const scene = plan.scenes.find((x) => x.id === sceneId) ?? null
      //: A clip that failed was refunded; the balance on screen should say so at once.
      if (scene?.state === 'failed') qc.invalidateQueries({ queryKey: keys.credits })
      return { plan, scene }
    },
    refetchInterval: (query) => {
      const state = query.state.data?.scene?.state
      return state === 'final' || state === 'failed' ? false : WHILE_WORKING
    },
  })
}

/**
 * Video from a script: the scenes are made from the words, then the storyboard's draft is
 * started at once, so the creator lands on pictures arriving rather than on an empty board
 * with a button to press. Answers with the project to open.
 */
export function useGenerateScript() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ScriptVideoIn) => {
      const made = as<CreationOut>((await generateScriptVideo({ body, throwOnError: true })).data)
      await projectsDraft({ path: { project_id: made.project_id }, throwOnError: true })
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a script will cost and run to, asked once typing settles — the server splits and
 *  times it exactly as it will when the scenes are made, so the price shown is the price held. */
export function useScriptQuote(script: string, voice: string | null) {
  const [settled, setSettled] = useState(script)
  useEffect(() => {
    const t = setTimeout(() => setSettled(script), 400)
    return () => clearTimeout(t)
  }, [script])
  const text = settled.trim()
  return useQuery({
    queryKey: ['generate', 'script-quote', text, voice],
    enabled: /[\p{L}\p{N}]/u.test(text),
    retry: false,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<ScriptQuoteOut>(
        (await generateScriptQuote({ body: { script: text, voice_id: voice }, throwOnError: true }))
          .data,
      ),
  })
}

/** What an ad of this length holds when its storyboard is drafted, and how many shots. */
export function useAdPrice(seconds: 15 | 30, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'ad-price', seconds, voice],
    placeholderData: (previous) => previous,
    staleTime: 10 * 60_000,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateAdPrice({ query: { seconds, voice }, throwOnError: true })).data,
      ),
  })
}

/** Shop ad: the shots are written, then drafted at once, like a script. */
export function useShopAd() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ShopAdIn) => {
      const made = as<CreationOut>((await generateShopAd({ body, throwOnError: true })).data)
      await projectsDraft({ path: { project_id: made.project_id }, throwOnError: true })
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a comic of this many pages holds, in this style and voice. */
export function useComicPrice(pages: number, style: string, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'comic-price', pages, style, voice],
    enabled: pages > 0,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateComicPrice({ query: { pages, style, voice }, throwOnError: true })).data,
      ),
  })
}

/** Comic to video: the pages are read and narrated, then drafted — redrawn if restyled. */
export function useComicVideo() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ComicVideoIn) => {
      const made = as<CreationOut>((await generateComicVideo({ body, throwOnError: true })).data)
      if (body.style !== 'keep') {
        await projectsDraft({ path: { project_id: made.project_id }, throwOnError: true })
      }
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What this many pictures cost in this shape. */
export function useImagePrice(count: number, aspect: string) {
  return useQuery({
    queryKey: ['generate', 'image-price', count, aspect],
    staleTime: 10 * 60_000,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateImagePriceOf({ query: { count, aspect }, throwOnError: true })).data,
      ),
  })
}

export function useAiImage() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ImageIn) =>
      as<CreationOut>((await generateAiImage({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** A Generate project's pictures as they land: polled until every one is drawn or failed. */
export function usePictures(projectId: string | null) {
  const qc = useQueryClient()
  return useQuery({
    queryKey: ['pictures', projectId ?? ''],
    enabled: Boolean(projectId),
    queryFn: async () => {
      const plan = as<PlanOut>(
        (await projectsGetPlan({ path: { project_id: projectId! }, throwOnError: true })).data,
      )
      if (plan.scenes.some((x) => x.state === 'failed')) {
        qc.invalidateQueries({ queryKey: keys.credits })
      }
      return plan.scenes
    },
    refetchInterval: (query) => {
      const scenes = query.state.data ?? []
      const done =
        scenes.length > 0 && scenes.every((x) => x.preview_asset_id || x.state === 'failed')
      return done ? false : WHILE_WORKING
    },
  })
}

/** What saying these words on camera costs, and how long they take — asked once typing settles. */
export function useTalkingQuote(words: string, voice: string | null) {
  const [settled, setSettled] = useState(words)
  useEffect(() => {
    const t = setTimeout(() => setSettled(words), 400)
    return () => clearTimeout(t)
  }, [words])
  const text = settled.trim()
  return useQuery({
    queryKey: ['generate', 'talking-quote', text, voice],
    enabled: /[\p{L}\p{N}]/u.test(text),
    retry: false,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<ScriptQuoteOut>(
        (await generateTalkingQuote({ body: { words: text, voice_id: voice }, throwOnError: true }))
          .data,
      ),
  })
}

export function useTalkingAvatar() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: TalkingIn) =>
      as<CreationOut>((await generateTalkingAvatar({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** Ask Lumina: the request read, and one tool set up to make it. Free; changes nothing. */
export function useAsk() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (text: string) =>
      as<ToolAsked>((await generateAsk({ body: { text }, throwOnError: true })).data),
  })
}

/** What a written video of this length holds, in this voice. */
export function useStoryPrice(seconds: 30 | 60 | 180, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'story-price', seconds, voice],
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<ScriptQuoteOut>(
        (await generateStoryPrice({ query: { seconds, voice }, throwOnError: true })).data,
      ),
  })
}

/** A story, the news, a recipe: written (or taken as written), then drafted at once. */
export function useStory() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: StoryIn) => {
      const made = as<CreationOut>((await generateStoryVideo({ body, throwOnError: true })).data)
      //: Not drafted here: the story is read first, then "Draw it" draws its cast and scenes.
      return made
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a trend tool will hold, from the inputs it will be made from. */
export function useEffectPrice(
  effect: EffectIn['effect'],
  video: string | null,
  words: string,
  voice: string | null,
  quality: VideoQuality = 'standard',
) {
  const [settled, setSettled] = useState(words)
  useEffect(() => {
    const t = setTimeout(() => setSettled(words), 400)
    return () => clearTimeout(t)
  }, [words])
  return useQuery({
    queryKey: ['generate', 'effect-price', effect, video, settled, voice, quality],
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateEffectPrice({
            query: { effect, video, words: settled, voice, quality },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** A trend: one scene, one job, one hold — answered with what to watch. */
export function useMakeEffect() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: EffectIn) =>
      as<CreationOut>((await generateEffect({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.credits })
      qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

/** What a change to one scene in the editor will hold. Null `effect`: nothing to price yet. */
export function useMagicPrice(
  sceneId: string | null,
  effect: MagicIn['effect'] | 'move' | null,
  video: string | null,
  /** The scene's line, for a lip sync: priced by how long it takes to say. */
  words = '',
) {
  return useQuery({
    queryKey: ['generate', 'magic-price', sceneId, effect, video, words],
    enabled: Boolean(sceneId && effect),
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateMagicPrice({
            path: { scene_id: sceneId ?? '' },
            query: { effect: effect ?? '', video },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Change one scene in the editor: one job, one hold, the picture before it kept. */
export function useMagic(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; body: MagicIn }) =>
      as<SceneOut>(
        (
          await generateMagic({
            path: { scene_id: args.sceneId },
            body: args.body,
            throwOnError: true,
          })
        ).data,
      ),
    { costs: true, inline: true },
  )
}

/** Keep the change, or put the picture from before it back. */
export function useSettleMagic(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { sceneId: string; keep: boolean }) =>
      as<SceneOut>(
        (
          await (args.keep ? generateKeepMagic : generateUndoMagic)({
            path: { scene_id: args.sceneId },
            throwOnError: true,
          })
        ).data,
      ),
    { inline: true },
  )
}

/** Up to three changes that would lift this video. Asked once per set of lines. */
export function useIdeas(projectId: string | null, ready: boolean) {
  return useQuery({
    queryKey: ['generate', 'ideas', projectId],
    enabled: Boolean(projectId && ready),
    staleTime: 60_000,
    queryFn: async () =>
      as<IdeaOut[]>(
        (await generateIdeas({ path: { project_id: projectId ?? '' }, throwOnError: true })).data,
      ),
  })
}

/** What moving every still scene would hold. `version` refetches it when the scenes change. */
export function useAnimatePrice(projectId: string | null, version: string) {
  return useQuery({
    queryKey: ['generate', 'animate-price', projectId, version],
    enabled: Boolean(projectId),
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateAnimatePrice({
            path: { project_id: projectId ?? '' },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Move every still scene at once — one hold per scene, refused whole when short. */
export function useAnimate(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async () =>
      as<AdPriceOut>(
        (await generateAnimate({ path: { project_id: projectId ?? '' }, throwOnError: true })).data,
      ),
    { costs: true, inline: true },
  )
}

/**
 * A PDF, CBZ or ZIP of a comic, split by the server into one picture per page.
 *
 * Sent as one plain form post: a chapter is a few megabytes, and the answer — the pages —
 * comes back with it, which the piece-by-piece upload path has no way to carry.
 */
export function useComicPages() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (file: File) => {
      const form = new FormData()
      form.append('file', file)
      const token = currentToken()
      const res = await fetch(`${API_BASE}/generate/comic/pages`, {
        method: 'POST',
        body: form,
        credentials: 'include',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      const body = await res.json().catch(() => null)
      if (!res.ok)
        throw new Error(
          messageOf(body, 'That file could not be read.') ?? 'That file could not be read.',
        )
      return as<PagesOut>(body)
    },
  })
}

/** How a generated video's scenes move and meet — Preview's Timing. Free; the export reads it. */
export function useSetMotion(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (body: MotionIn) =>
      as<MotionIn>(
        (
          await generateSetMotion({
            path: { project_id: projectId ?? '' },
            body,
            throwOnError: true,
          })
        ).data,
      ),
    { inline: true },
  )
}

/** What "Draw it" will hold for a story, with the cast members left out of it. */
export function useDrawPrice(
  projectId: string | null,
  skip: string[],
  enabled: boolean,
  quality: VideoQuality = 'standard',
) {
  return useQuery({
    queryKey: ['generate', 'draw-price', projectId, skip.join(), quality],
    enabled: Boolean(projectId) && enabled,
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<DrawQuoteOut>(
        (
          await generateDrawPrice({
            path: { project_id: projectId ?? '' },
            query: { skip, quality },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Draw the story: its cast once each, every scene, the voice — one hold per job, all now. */
export function useDraw(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async ({ skip, quality }: { skip: string[]; quality: VideoQuality }) =>
      as<DrawQuoteOut>(
        (
          await generateDraw({
            path: { project_id: projectId ?? '' },
            body: { skip, quality },
            throwOnError: true,
          })
        ).data,
      ),
    { costs: true, inline: true },
  )
}

/** New music made for a video by Lyria, in place of what it has. Lands on the plan's mix. */
export function useMakeMusic(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (mood: string) =>
      (
        await generateMakeMusic({
          path: { project_id: projectId ?? '' },
          body: { mood },
          throwOnError: true,
        })
      ).data,
    { costs: true, inline: true },
  )
}

/** The kinds of explainer, each with ideas to tap. */
export function useExplainerPacks() {
  return useQuery({
    queryKey: ['generate', 'explainer-packs'],
    staleTime: Infinity,
    queryFn: async () =>
      as<ExplainerPackOut[]>((await generateExplainerPacks({ throwOnError: true })).data),
  })
}

/** About what an explainer costs before it is written; the exact sum comes with its lines. */
export function useExplainerPrice(language: string | null, voice: string | null) {
  return useQuery({
    queryKey: ['generate', 'explainer-price', language, voice],
    placeholderData: (previous) => previous,
    queryFn: async () =>
      as<AdPriceOut>(
        (await generateExplainerPrice({ query: { language, voice }, throwOnError: true })).data,
      ),
  })
}

/** Research a topic and write it: lines, shots and sources, waiting for "Make it". */
export function useMakeExplainer() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: ExplainerIn) =>
      as<CreationOut>((await generateExplainer({ body, throwOnError: true })).data),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.projects }),
  })
}

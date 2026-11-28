/**
 * The project's own edit, as the Studio reads and sets it: its name, where the picture sits
 * in each shape, its text layers and blurred regions, the edit itself (trims, cuts, joined
 * videos, a clip's moments), a narration's pictures, and many lines changed at once.
 *
 * Every setting here is the project's, not the channel's — a fact about this footage — so
 * each setter writes to this project only.
 */
import { useCallback } from 'react'

import type { BlurIn, ClipIn, FramingIn, ProjectOut, StickerLayerIn, TextLayerIn } from '@lumina/client'

import {
  useChooseMoments,
  useChoosePicture,
  useEditLines,
  useJoinClip,
  useRenameProject,
  useSequence,
  useSetBlurs,
  useSetFraming,
  useSetSequence,
  useSetStickers,
  useSetTexts,
  useUpload,
} from '../api/queries'

export function useEditing(
  projectId: string | null,
  recipe: string,
  projects: { data?: ProjectOut[] | undefined },
) {
  /*
   * Where the picture sits in each export shape — `{x, y, zoom}` keyed by aspect.
   *
   * On the project rather than the channel: it is a fact about *this* footage. Where a face is
   * in one interview says nothing about the next one.
   */
  /** Rename the video. Its name only — nothing is re-planned or re-rendered. */
  const renameMut = useRenameProject(projectId)
  const renameProject = useCallback(
    (title: string) => {
      const next = title.trim()
      if (next) renameMut.mutate(next.slice(0, 80))
    },
    [renameMut],
  )
  const setFramingMut = useSetFraming(projectId)
  const project = projects.data?.find((p) => p.id === projectId)
  const framing = project?.framing ?? {}
  const setFraming = useCallback(
    (aspect: string, f: FramingIn) => {
      if (!projectId) return
      const unit = (v: number | undefined) =>
        v === undefined ? null : Math.min(1, Math.max(0, Number(v.toFixed(4))))
      setFramingMut.mutate({
        aspect,
        framing: {
          x: unit(f.x) ?? 0.5,
          y: unit(f.y) ?? 0.5,
          zoom: Math.min(10, Math.max(1, Number((f.zoom ?? 1).toFixed(3)))),
          background:
            f.background === 'blur' || f.background === 'color' || f.background === 'image' ? f.background : 'black',
          //: The picture behind the footage when the background is one — an upload.
          background_image: f.background_image || null,
          //: A frame over the whole video — an upload.
          //: The background picture stretched rather than cropped.
          image_stretch: f.image_stretch === true,
          color: /^#[0-9a-fA-F]{6}$/.test(f.color ?? '') ? f.color : '#000000',
          //: How blurred the backdrop is, 0–100; 40 is the one blur there was before.
          blur: Math.min(100, Math.max(0, Math.round(f.blur ?? 40))),
          //: How much darker the backdrop is, 0–100; 12 is the darkening there was before.
          dim: Math.min(100, Math.max(0, Math.round(f.dim ?? 12))),
          //: The picture as a card: its glow and its border, none unless chosen.
          glow: Math.min(100, Math.max(0, Math.round(f.glow ?? 0))),
          border: Math.min(100, Math.max(0, Math.round(f.border ?? 0))),
          border_color: /^#[0-9a-fA-F]{6}$/.test(f.border_color ?? '') ? f.border_color : '#ffffff',
          flip: f.flip === true,
          //: Three panels: the picture in the middle band, the same moment above and below.
          panels: f.panels === true,
          panel_size: Math.min(40, Math.max(10, Math.round(f.panel_size ?? 25))),
          top_x: unit(f.top_x) ?? 0.5,
          top_y: unit(f.top_y) ?? 0.5,
          top_zoom: Math.min(10, Math.max(1, Number((f.top_zoom ?? 1).toFixed(3)))),
          bottom_x: unit(f.bottom_x) ?? 0.5,
          bottom_y: unit(f.bottom_y) ?? 0.5,
          bottom_zoom: Math.min(10, Math.max(1, Number((f.bottom_zoom ?? 1).toFixed(3)))),
          //: A picture in a side panel in place of the footage — one of the uploads.
          top_image: f.top_image || null,
          bottom_image: f.bottom_image || null,
          top_none: f.top_none === true,
          bottom_none: f.bottom_none === true,
        },
      })
    },
    [projectId, setFramingMut],
  )

  //: Text layers over the video — as many as the creator adds, like subtitles.
  const setTextsMut = useSetTexts(projectId)
  const textLayers = project?.texts?.layers ?? []
  const setTextLayers = useCallback(
    (layers: TextLayerIn[]) => {
      if (projectId) setTextsMut.mutate(layers)
    },
    [projectId, setTextsMut],
  )

  //: Regions of the footage to blur — old subtitles, logos — on the source picture.
  const setBlursMut = useSetBlurs(projectId)
  const blurRegions = project?.blurs?.regions ?? []
  const setBlurRegions = useCallback(
    (regions: BlurIn[]) => {
      if (projectId) setBlursMut.mutate(regions)
    },
    [projectId, setBlursMut],
  )

  //: Stickers over the video — like, subscribe, the bell — from the built-in catalogue.
  const setStickersMut = useSetStickers(projectId)
  const stickerLayers = project?.stickers?.layers ?? []
  const setStickerLayers = useCallback(
    (layers: StickerLayerIn[]) => {
      if (projectId) setStickersMut.mutate(layers)
    },
    [projectId, setStickersMut],
  )

  /*
   * The edit: trims, cuts and joined videos. Only the projects made from the creator's own
   * footage have one — the others make their pictures. A clip's starts as its chosen moments
   * (`domain.plan.PLAYS_EDIT`).
   */
  const editable =
    recipe === 'subtitle_only' ||
    recipe === 'dub' ||
    recipe === 'recap' ||
    recipe === 'clip_long_video'
  const sequenceQuery = useSequence(projectId, editable)
  const setSequenceMut = useSetSequence(projectId)
  const setSequence = useCallback(
    (clips: ClipIn[]) => {
      if (projectId) setSequenceMut.mutate(clips)
    },
    [projectId, setSequenceMut],
  )
  //: Which moments a clip is made of — the server rebuilds its edit from them.
  const chooseMomentsMut = useChooseMoments(projectId)
  const chooseMoments = useCallback(
    (starts: number[]) => {
      if (projectId && starts.length) chooseMomentsMut.mutate(starts)
    },
    [projectId, chooseMomentsMut],
  )
  const uploadMut = useUpload()
  //: Narrate: which of the video's pictures shows under a line.
  const choosePictureMut = useChoosePicture(projectId)
  //: Fired and forgotten by the picker, so `mutate`: a failure is the cache's toast rather
  //: than a rejected promise nothing is waiting on.
  const choosePicture = useCallback(
    (sceneId: string, assetId: string) => choosePictureMut.mutate({ sceneId, assetId }),
    [choosePictureMut],
  )
  const joinMut = useJoinClip(projectId)
  /** Upload a video (and its subtitle file, if given) and join it onto the end. */
  const joinClip = useCallback(
    async (video: File, transcript?: File | null) => {
      const up = await uploadMut.mutateAsync(video)
      const srt = transcript ? await uploadMut.mutateAsync(transcript) : null
      await joinMut.mutateAsync({ asset_id: up.asset_id, transcript_asset_id: srt?.asset_id })
    },
    [uploadMut, joinMut],
  )

  //: Many lines at once — find-and-replace and its undo. Resolves once they have landed.
  const editLinesMut = useEditLines(projectId)
  const editLines = useCallback(
    (lines: { scene_id: string; text: string }[]) => editLinesMut.mutateAsync(lines),
    [editLinesMut],
  )

  return {
    renameProject,
    framing,
    setFraming,
    textLayers,
    setTextLayers,
    blurRegions,
    setBlurRegions,
    stickerLayers,
    setStickerLayers,
    editable,
    sequenceQuery,
    setSequence,
    chooseMomentsMut,
    chooseMoments,
    uploadMut,
    choosePicture,
    joinMut,
    joinClip,
    editLines,
  }
}

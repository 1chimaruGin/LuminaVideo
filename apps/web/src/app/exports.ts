/**
 * Making the video: rendering it in one shape or several with the caption look as it stands,
 * the shape the editor is on, and Export — which makes the file and opens the delivery page.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import type { NewRender, PlanOut, RenderOut } from '@lumina/client'

import { messageOf, shortfallOf, type Shortfall } from '../api/errors'
import { useSetEditShape, useStartRender } from '../api/queries'
import { canMakeHere, Cancelled, chooseFile, makeHere, NeedsServer, save, type Making } from '../export/run'
import type { useKit } from './kit'
import { formatsOf } from './rows'
import type { Screen } from './data'

/** How much picture an export keeps for its size: a bitrate per pixel on the server. */
export type ExportQuality = NonNullable<NewRender['quality']>
/** A smaller short edge than the video allows, or null for the largest it allows. */
export type ExportResolution = NewRender['resolution'] | null
/** Where the picture is made: our server's render pool, or this browser. */
export type ExportWhere = NonNullable<NewRender['target']>
/** An export being made in this browser, as the Export panel shows it. */
export type MakingHere =
  | Making
  //: `file`: the creator's chosen file, named; `downloads`: no save dialog, downloaded.
  | { stage: 'saved'; to: 'file' | 'downloads'; name: string }
  | { stage: 'failed'; message: string; needsServer: boolean }

/** The file a browser export is saved as: the project's name and the shape. */
const fileName = (title: string | undefined, aspect: string) =>
  `${(title || 'Lumina video').replace(/[\\/:*?"<>|]+/g, ' ').trim()} ${aspect.replace(':', 'x')}.mp4`

export function useExports(
  projectId: string | null,
  plan: PlanOut | undefined,
  renders: RenderOut[] | undefined,
  kit: ReturnType<typeof useKit>,
  go: (next: Screen) => void,
  setShortfall: (short: Shortfall | null) => void,
) {
  const qc = useQueryClient()
  const startRender = useStartRender(projectId)

  //: An export settles its credits when it finishes — committed if it was made, refunded if
  //: it failed — so the balance is asked again whenever the number still being made drops.
  const unfinished = (renders ?? []).filter(
    (r) => r.status !== 'ready' && r.status !== 'failed',
  ).length
  const wasUnfinished = useRef(unfinished)
  useEffect(() => {
    if (unfinished < wasUnfinished.current) void qc.invalidateQueries({ queryKey: ['credits'] })
    wasUnfinished.current = unfinished
  }, [unfinished, qc])

  const {
    captionStyle,
    captionBottom,
    captionScale,
    captionWidth,
    captionX,
    captionPicX,
    captionPicBottom,
    captionKaraoke,
    captionRows,
    captionTypeface,
    captionColor,
    captionBold,
    captionItalic,
    captionBackground,
    captionBackgroundOpacity,
    captionShadow,
    captionShadowBlur,
    captionStroke,
    captionStrokeWidth,
    captionRing,
    captionRingWidth,
    captionHighlight,
  } = kit

  //: The file's size and quality, chosen at Export and kept for every export after it.
  const [quality, setQuality] = useState<ExportQuality>('recommended')
  const [resolution, setResolution] = useState<ExportResolution>(null)
  //: The picture made here when this browser can and the video is footage (the server says
  //: which: `exports_in_browser`). Where it is offered it is the default: free to the
  //: creator, and it keeps the render pool — one machine, one export at a time — for the
  //: exports only it can make. "Our server" stays one press away.
  const hereOffered = Boolean(plan?.exports_in_browser) && canMakeHere()
  const [where, setWhere] = useState<ExportWhere>('browser')
  const [here, setHere] = useState<MakingHere | null>(null)

  /**
   * Render one shape, or several.
   *
   * Several go in one request because the endpoint already takes a list. Calling a single
   * `useMutation` three times in a loop fires three requests whose pending and error state
   * all land on the same hook — so two of the three answers are unobservable, and a partial
   * failure looks exactly like a success.
   */
  const render = useCallback(
    (
      aspect: string | string[],
      made?: { target: ExportWhere; onStarted: (rows: RenderOut[]) => void },
    ) => {
      startRender.mutate(
        {
          aspects: Array.isArray(aspect) ? aspect : [aspect],
          quality,
          resolution,
          target: made?.target ?? 'server',
          caption_style: captionStyle,
          caption_bottom: captionBottom,
          caption_scale: captionScale,
          caption_width: captionWidth,
          caption_x: captionX,
          caption_pic_x: captionPicX,
          caption_pic_bottom: captionPicBottom,
          caption_karaoke: captionKaraoke,
          caption_rows: captionRows,
          caption_typeface: captionTypeface,
          caption_color: captionColor,
          caption_bold: captionBold,
          caption_italic: captionItalic,
          caption_background: captionBackground,
          caption_background_opacity: captionBackgroundOpacity,
          caption_shadow: captionShadow,
          caption_shadow_blur: captionShadowBlur,
          caption_stroke: captionStroke,
          caption_stroke_width: captionStrokeWidth,
          caption_ring: captionRing,
          caption_ring_width: captionRingWidth,
          caption_highlight: captionHighlight,
        },
        {
          onSuccess: (rows) => made?.onStarted(rows),
          //: An export costs credits now; a refusal for want of them is a number, not a fault.
          onError: (err) => {
            setShortfall(shortfallOf(err))
            if (made) setHere({ stage: 'failed', message: messageOf(err, 'That did not work.') ?? 'That did not work.', needsServer: false })
          },
        },
      )
    },
    [
      startRender,
      setShortfall,
      quality,
      resolution,
      captionStyle,
      captionBottom,
      captionScale,
      captionWidth,
      captionX,
      captionPicX,
      captionPicBottom,
      captionKaraoke,
      captionRows,
      captionTypeface,
      captionColor,
      captionBold,
      captionItalic,
      captionBackground,
      captionBackgroundOpacity,
      captionShadow,
      captionShadowBlur,
      captionStroke,
      captionStrokeWidth,
      captionRing,
      captionRingWidth,
      captionHighlight,
    ],
  )

  /*
   * Export: the video exactly as it stands in the editor, in the shape being edited — then the
   * delivery page, opened on that shape to show it being made and to download it.
   *
   * Pressing Export always makes one: that is what the button says. A file already made is
   * reached from the Exported tab, not by pressing Export again. One still being made is left
   * to finish rather than started twice.
   */
  const [exportShape, setExportShape] = useState<string | null>(null)

  /*
   * The shape the editor is on, kept with the project.
   *
   * It was the editor's own state, so every visit opened on "original" again — pick 9:16,
   * go to Words and back, and the preview had quietly changed shape under the captions
   * placed for it. "Original" is where a new upload starts; once a shape is picked, the
   * project keeps it, on any device.
   */
  const editShapeMut = useSetEditShape(projectId)
  //: A made video (Generate) has no footage to keep the shape of: its own shape is the one.
  const editShape =
    plan?.edit_shape ?? (plan?.source_asset_id ? 'original' : (plan?.aspect ?? 'original'))
  const setEditShape = useCallback(
    (id: string) => {
      if (projectId && id !== editShape) editShapeMut.mutate(id)
    },
    [projectId, editShape, editShapeMut],
  )
  const formats = useMemo(() => formatsOf(renders), [renders])
  /*
   * Made here: the server describes it (captions drawn, sound mixed), this browser makes the
   * picture, and the file is saved to the creator's disk — the editor stays where it is, and
   * the Export panel shows how far it has got.
   */
  const stopping = useRef<AbortController | null>(null)
  const exportHere = useCallback(
    async (aspect: string) => {
      const name = fileName(plan?.title, aspect)
      //: Asked first, straight from the click: the save dialog needs the gesture, and the
      //: video is then written into the chosen file as it is made.
      let file: FileSystemFileHandle | null
      try {
        file = await chooseFile(name)
      } catch (err) {
        if (err instanceof Cancelled) return
        throw err
      }
      const stop = new AbortController()
      stopping.current = stop
      setHere({ stage: 'preparing', done: 0 })
      render([aspect], {
        target: 'browser',
        onStarted: (rows) => {
          const row = rows[0]
          if (!row) return
          makeHere(row.id, setHere, { file, signal: stop.signal })
            .then((video) => {
              if (video) save(video, name)
              setHere({ stage: 'saved', to: file ? 'file' : 'downloads', name: file?.name ?? name })
            })
            .catch((err: unknown) =>
              setHere(
                err instanceof Cancelled
                  ? null
                  : {
                      stage: 'failed',
                      message: err instanceof Error ? err.message : 'Making the video did not work.',
                      needsServer: err instanceof NeedsServer,
                    },
              ),
            )
            .finally(() => {
              if (stopping.current === stop) stopping.current = null
            })
        },
      })
    },
    [render, plan?.title],
  )
  //: Making it here, closing the tab loses it: the browser asks first.
  const makingNow = here?.stage === 'preparing' || here?.stage === 'making'
  useEffect(() => {
    if (!makingNow) return
    const hold = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', hold)
    return () => window.removeEventListener('beforeunload', hold)
  }, [makingNow])
  const exportVideo = useCallback(
    (aspect: string) => {
      if (where === 'browser' && hereOffered) {
        void exportHere(aspect)
        return
      }
      if (formats[aspect] !== 'working') render([aspect])
      setExportShape(aspect)
      go('deliver')
    },
    [formats, render, go, where, hereOffered, exportHere],
  )
  //: A browser's export that turned out to need the server: made there instead, as asked.
  const exportOnServer = useCallback(
    (aspect: string) => {
      setHere(null)
      setWhere('server')
      if (formats[aspect] !== 'working') render([aspect])
      setExportShape(aspect)
      go('deliver')
    },
    [formats, render, go],
  )

  return {
    render,
    startRender,
    exportQuality: quality,
    setExportQuality: setQuality,
    exportResolution: resolution,
    setExportResolution: setResolution,
    exportHereOffered: hereOffered,
    exportWhere: hereOffered ? where : ('server' as const),
    setExportWhere: setWhere,
    exportMaking: here,
    clearExportMaking: () => setHere(null),
    stopExportMaking: () => stopping.current?.abort(),
    exportOnServer,
    //: Why the last render request was refused, in the server's own words. Surfaced because
    //: the button used to fire and ignore the answer: a refusal left the screen unchanged,
    //: which reads as a broken button rather than as a reason.
    renderError: startRender.isError ? messageOf(startRender.error, 'That did not work.') : null,
    //: Whether that refusal was a price not met, so the screen can offer the way to credits.
    renderShort: shortfallOf(startRender.error) !== null,
    exportVideo,
    exportShape,
    editShape,
    setEditShape,
    formats,
  }
}

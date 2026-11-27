/**
 * The identity kit as the Studio reads and sets it: the channel's language, whose mark goes
 * on the video, the kept terms and saved names, and how every caption looks and sits.
 *
 * Every setting here is the channel's, not the project's — set once, every later video
 * inherits it — so each setter is one write to the channel's identity document.
 */
import { useCallback, useMemo } from 'react'

import type { TextLayerIn } from '@lumina/client'

import { useChannel, useEditChannel, useUpload } from '../api/queries'
import { clampSize } from './data'
import type { Name } from './rows'
import { TITLES_KEPT, type SavedTitle, savedLayer, titlesFrom } from './titles'
import { toastError } from './toasts'

/** A caption placed on the frame rather than the picture: its picture spot is let go. */
const UNPINNED = { caption_pic_x: null, caption_pic_bottom: null }

export function useKit(projectId: string | null) {
  const channel = useChannel()
  const editChannel = useEditChannel({ fromProject: projectId })
  const uploadAsset = useUpload()

  /**
   * Language and caption style live on the channel, not in component state.
   *
   * This is the identity kit — the whole promise is that setting it once makes episode two
   * inherit from episode one. A `useState` here would be a settings screen that appears to
   * save and forgets on reload, which is worse than not offering the control.
   */
  const language = channel.data?.language ?? 'en'
  //: White words with a thin dark edge until another look is picked — never the old amber plate.
  const captionStyle = String(channel.data?.identity?.caption_style ?? 'outline')
  /**
   * Whose mark goes on the finished video.
   *
   * `lumina` by default — a channel that has said nothing gets ours. `own` uses the logo on
   * this kit; `none` leaves the frame clean. The render honours whatever is set here, so the
   * paywall belongs in front of *this control*, not inside the render.
   */
  const watermark = String(channel.data?.identity?.watermark ?? 'lumina')
  const logoAssetId = channel.data?.logo_asset_id ?? null
  const voiceReady = Boolean(channel.data?.voice_profile_asset_id)

  const setLanguage = useCallback(
    (code: string) => editChannel.mutate({ language: code }),
    [editChannel],
  )
  const setWatermark = useCallback(
    (choice: 'lumina' | 'own' | 'none') =>
      //: Merged server-side into the existing document, so choosing a mark cannot drop the
      //: caption style sitting beside it.
      editChannel.mutate({ identity: { watermark: choice } }),
    [editChannel],
  )
  /**
   * Upload a logo and select it in one action.
   *
   * Two requests, one intention: a creator who picks a file has already decided they want it
   * used, and making them press a second button to say so would be a form rather than a
   * choice.
   */
  const setLogo = useCallback(
    async (file: File) => {
      //: Never rejects: the screen fires and forgets, so the failure is said here.
      let asset
      try {
        asset = await uploadAsset.mutateAsync(file)
      } catch (err) {
        toastError(err, 'That logo could not be uploaded. Try again.')
        return
      }
      editChannel.mutate({ logo_asset_id: asset.asset_id, identity: { watermark: 'own' } })
    },
    [uploadAsset, editChannel],
  )
  const setCaptionStyle = useCallback(
    (id: string) => editChannel.mutate({ identity: { caption_style: id } }),
    [editChannel],
  )
  /**
   * Where captions sit, as a share of the frame up from the bottom.
   *
   * On the identity kit rather than the project, alongside the style: it is part of how a
   * channel's videos look, and a creator who moves the captions off their face once means it
   * for every episode. `design-brief.md` calls that inheritance the point of the kit.
   */
  /**
   * Words that must survive translation exactly as written.
   *
   * "Computer" in a Burmese sentence stays "Computer" — that is how it is said, and the
   * dictionary equivalent reads as stilted or plain wrong. Product names, brands, acronyms
   * and most technical vocabulary behave the same way in every language here.
   *
   * On the identity kit rather than the project because a creator's technical vocabulary is
   * stable across everything they make: re-typing it per video is not a thing anyone will do.
   */
  const glossary = useMemo(
    () => termsOf(channel.data?.identity?.glossary),
    [channel.data?.identity?.glossary],
  )

  /*
   * Names with a fixed translation, kept in the same list as objects.
   *
   * A series has the same people and places in every episode, and a translator left to itself
   * spells them differently each time. The creator saves the spelling while editing one
   * episode — `{ term: 'Kyaw Kyaw', as: { ja: 'チョーチョー' } }` — and every later
   * translation into that language uses it. On the identity kit for the same reason as the
   * kept terms: that is what the next episode inherits.
   */
  const names = useMemo(
    () => namesOf(channel.data?.identity?.glossary),
    [channel.data?.identity?.glossary],
  )
  /*
   * The list as the server has it now, read again just before a save changes it. Names are
   * added to it by translating an episode, on the server, while this editor is open: saved
   * from the copy read when the editor opened, one spelling kept by hand wrote back that old
   * list and erased the twelve an episode's translation had just learned (27 November).
   */
  const latest = useCallback(async () => {
    const raw = (await channel.refetch()).data?.identity?.glossary ?? channel.data?.identity?.glossary
    return { terms: termsOf(raw), named: namesOf(raw) }
  }, [channel])

  const saveGlossary = useCallback(
    (terms: string[], named: Name[]) => {
      // Deduplicated case-insensitively: the list goes into every translation prompt, and
      // "Computer" twice is a wasted instruction rather than a stronger one.
      const seen = new Map<string, string>()
      for (const t of terms.map((x) => x.trim()).filter(Boolean)) {
        if (!seen.has(t.toLowerCase())) seen.set(t.toLowerCase(), t)
      }
      editChannel.mutate({
        identity: { glossary: [...[...seen.values()].slice(0, 200), ...named.slice(0, 200)] },
      })
    },
    [editChannel],
  )

  /*
   * Saved titles: text the creator wrote once, kept to put on the next video in one press
   * (`app/titles`). On the kit, as the names are, because a series' title card is the same on
   * every episode.
   */
  const titles = useMemo(
    () => titlesFrom(channel.data?.identity?.titles),
    [channel.data?.identity?.titles],
  )
  const saveTitles = useCallback(
    (next: SavedTitle[]) =>
      editChannel.mutate({ identity: { titles: next.slice(0, TITLES_KEPT) } }),
    [editChannel],
  )
  /** Keep a text layer among the saved titles, under a name. */
  const saveTitle = useCallback(
    (name: string, layer: TextLayerIn) =>
      saveTitles([
        ...titles,
        { id: `t${Date.now().toString(36)}`, name: name.trim() || 'Title', layer: savedLayer(layer) },
      ]),
    [saveTitles, titles],
  )
  const forgetTitle = useCallback(
    (id: string) => saveTitles(titles.filter((t) => t.id !== id)),
    [saveTitles, titles],
  )

  //: Each keeps the other half of the list as the server has it now (`latest`).
  const setGlossary = useCallback(
    (terms: string[]) => void latest().then(({ named }) => saveGlossary(terms, named)),
    [saveGlossary, latest],
  )
  const setNames = useCallback(
    (named: Name[]) => void latest().then(({ terms }) => saveGlossary(terms, named)),
    [saveGlossary, latest],
  )
  /** Save one spelling of one name, merged into whatever that name already has — in the
   *  list as it is now, with every name learned since the editor opened. */
  const rememberName = useCallback(
    (term: string, language: string, spelled: string) =>
      void latest().then(({ terms, named }) => {
        const key = term.trim().toLowerCase()
        const found = named.find((n) => n.term.toLowerCase() === key)
        saveGlossary(
          terms,
          found
            ? named.map((n) => (n === found ? { ...n, as: { ...n.as, [language]: spelled.trim() } } : n))
            : [...named, { term: term.trim(), as: { [language]: spelled.trim() } }],
        )
      }),
    [latest, saveGlossary],
  )

  const captionBottom = Number(channel.data?.identity?.caption_bottom ?? 0.16)
  //: The caption box: how wide it runs before it wraps, and where its middle sits — shares of
  //: the frame's width. 0.84 centred is the margin captions always had.
  const captionWidth = Number(channel.data?.identity?.caption_width ?? 0.84)
  const captionX = Number(channel.data?.identity?.caption_x ?? 0.5)
  //: Where the caption is pinned on the *picture* — its middle, and its bottom up from the
  //: picture's bottom — so it keeps that spot of the footage in every shape and framing. Null
  //: until a caption is placed on footage; `captionX`/`captionBottom` hold until then.
  const pin = (v: unknown) => (v == null || v === '' ? null : Number(v))
  const captionPicX = pin(channel.data?.identity?.caption_pic_x)
  const captionPicBottom = pin(channel.data?.identity?.caption_pic_bottom)
  //: Caption size as a multiplier on the default (5% of the frame's short edge).
  const captionScale = Number(channel.data?.identity?.caption_scale ?? 1)
  /*
   * Whether captions highlight word by word, or hold each line whole.
   *
   * On the identity kit rather than per render: it is a property of how the channel looks,
   * the same as the style and the size, and a creator who wants still captions wants them on
   * every video rather than remembering it at each export.
   */
  //: Held still unless the creator asks for words to light up as they are said.
  const captionKaraoke = channel.data?.identity?.caption_karaoke === true
  const setCaptionKaraoke = useCallback(
    (on: boolean) => editChannel.mutate({ identity: { caption_karaoke: on } }),
    [editChannel],
  )
  /*
   * How many rows a caption may take. Two is the norm; one shows a longer line as one-row
   * pieces, each while its own words are said (`captions.one_row` on the server). On the kit,
   * like karaoke: it is how the channel's captions look, not a choice made at each export.
   */
  const captionRows: 1 | 2 = channel.data?.identity?.caption_rows === 1 ? 1 : 2
  const setCaptionRows = useCallback(
    (rows: 1 | 2) => editChannel.mutate({ identity: { caption_rows: rows } }),
    [editChannel],
  )
  /** The captions' face — one of `GET /fonts` typefaces. On the kit, like the style. */
  const captionTypeface = String(channel.data?.identity?.caption_typeface ?? 'sans')
  const setCaptionTypeface = useCallback(
    (id: string) => editChannel.mutate({ identity: { caption_typeface: id } }),
    [editChannel],
  )
  /** The words' own colour and weight over the style's — null keeps the style's colour. */
  const rawColor = channel.data?.identity?.caption_color
  const captionColor = typeof rawColor === 'string' && rawColor ? rawColor : null
  const captionBold = channel.data?.identity?.caption_bold === true
  const captionItalic = channel.data?.identity?.caption_italic === true
  /** A plate and a drop shadow over the style's own: a colour and a number each. */
  const identityHex = (key: string) => {
    const raw = channel.data?.identity?.[key]
    return typeof raw === 'string' && raw ? raw : null
  }
  const identityUnit = (key: string) => {
    const raw = channel.data?.identity?.[key]
    return typeof raw === 'number' ? raw : null
  }
  const captionBackground = identityHex('caption_background')
  const captionBackgroundOpacity = identityUnit('caption_background_opacity')
  const captionShadow = identityHex('caption_shadow')
  const captionShadowBlur = identityUnit('caption_shadow_blur')
  /** A second outline outside the first, and the spoken word's colour; null for neither. */
  const captionRing = identityHex('caption_ring')
  const captionRingWidth = identityUnit('caption_ring_width')
  const captionHighlight = identityHex('caption_highlight')
  const setCaptionColor = useCallback(
    (color: string | null) => editChannel.mutate({ identity: { caption_color: color } }),
    [editChannel],
  )
  const setCaptionBold = useCallback(
    (on: boolean) => editChannel.mutate({ identity: { caption_bold: on } }),
    [editChannel],
  )
  /** The words' outline colour ("Stroke") over the style's; null keeps the style's. */
  const rawStroke = channel.data?.identity?.caption_stroke
  const captionStroke = typeof rawStroke === 'string' && rawStroke ? rawStroke : null
  const setCaptionStroke = useCallback(
    (color: string | null) => editChannel.mutate({ identity: { caption_stroke: color } }),
    [editChannel],
  )
  /*
   * Several of the caption's format settings in one save — what the Format menu's reset does.
   * One write rather than one per setting: three saves of the same identity document in
   * flight at once can land in any order.
   */
  const setCaptionFormat = useCallback(
    (patch: {
      style?: string
      size?: number
      typeface?: string
      bold?: boolean
      italic?: boolean
      color?: string | null
      background?: string | null
      backgroundOpacity?: number | null
      shadow?: string | null
      shadowBlur?: number | null
      stroke?: string | null
      strokeWidth?: number | null
      ring?: string | null
      ringWidth?: number | null
      highlight?: string | null
    }) => {
      const identity: Record<string, unknown> = {}
      if (patch.style !== undefined) identity.caption_style = patch.style
      if (patch.size !== undefined) identity.caption_scale = clampSize(patch.size)
      if (patch.typeface !== undefined) identity.caption_typeface = patch.typeface
      if (patch.bold !== undefined) identity.caption_bold = patch.bold
      if (patch.italic !== undefined) identity.caption_italic = patch.italic
      if (patch.background !== undefined) identity.caption_background = patch.background
      if (patch.backgroundOpacity !== undefined)
        identity.caption_background_opacity = patch.backgroundOpacity
      if (patch.shadow !== undefined) identity.caption_shadow = patch.shadow
      if (patch.shadowBlur !== undefined) identity.caption_shadow_blur = patch.shadowBlur
      if (patch.color !== undefined) identity.caption_color = patch.color
      if (patch.stroke !== undefined) identity.caption_stroke = patch.stroke
      if (patch.strokeWidth !== undefined)
        identity.caption_stroke_width =
          patch.strokeWidth === null
            ? null
            : Math.min(0.4, Math.max(0.02, Number(patch.strokeWidth.toFixed(3))))
      if (patch.ring !== undefined) identity.caption_ring = patch.ring
      if (patch.ringWidth !== undefined)
        identity.caption_ring_width =
          patch.ringWidth === null
            ? null
            : Math.min(0.3, Math.max(0.02, Number(patch.ringWidth.toFixed(3))))
      if (patch.highlight !== undefined) identity.caption_highlight = patch.highlight
      editChannel.mutate({ identity })
    },
    [editChannel],
  )
  /** Its thickness in em of the caption's size; null keeps the style's. */
  const rawStrokeWidth = Number(channel.data?.identity?.caption_stroke_width)
  const captionStrokeWidth = rawStrokeWidth > 0 ? rawStrokeWidth : null
  const setCaptionStrokeWidth = useCallback(
    (w: number | null) =>
      editChannel.mutate({
        identity: {
          caption_stroke_width:
            w === null ? null : Math.min(0.4, Math.max(0.02, Number(w.toFixed(3)))),
        },
      }),
    [editChannel],
  )
  const setCaptionScale = useCallback(
    (v: number) =>
      editChannel.mutate({
        identity: { caption_scale: clampSize(v) },
      }),
    [editChannel],
  )
  /*
   * Resizing and moving the box sideways, saved together: a handle dragged on the left edge
   * changes both the width and the middle, and two saves would draw a half-step between them.
   */
  const setCaptionBox = useCallback(
    (box: { width?: number; x?: number }) =>
      editChannel.mutate({
        identity: {
          ...(box.width != null
            ? { caption_width: Math.min(0.96, Math.max(0.3, Number(box.width.toFixed(3)))) }
            : {}),
          ...(box.x != null
            ? {
                caption_x: Math.min(1, Math.max(0, Number(box.x.toFixed(3)))),
                //: Placed on the frame, so no longer pinned to the picture.
                ...UNPINNED,
              }
            : {}),
        },
      }),
    [editChannel],
  )
  const setCaptionBottom = useCallback(
    (v: number) =>
      editChannel.mutate({
        identity: {
          caption_bottom: Math.min(0.85, Math.max(0.02, Number(v.toFixed(3)))),
          ...UNPINNED,
        },
      }),
    [editChannel],
  )
  /*
   * A caption placed on the footage: where it is in this frame, and where that is on the
   * picture, saved together. The picture spot is what every shape and the export place it by;
   * the frame spot is kept beside it for anything that reads only that.
   */
  const setCaptionSpot = useCallback(
    (spot: { x: number; bottom: number; picX: number; picBottom: number }) =>
      editChannel.mutate({
        identity: {
          caption_x: Math.min(1, Math.max(0, Number(spot.x.toFixed(3)))),
          caption_bottom: Math.min(0.85, Math.max(0.02, Number(spot.bottom.toFixed(3)))),
          caption_pic_x: Number(spot.picX.toFixed(4)),
          caption_pic_bottom: Number(spot.picBottom.toFixed(4)),
        },
      }),
    [editChannel],
  )

  return {
    channel,
    language,
    captionStyle,
    watermark,
    logoAssetId,
    voiceReady,
    setLanguage,
    setWatermark,
    setLogo,
    setCaptionStyle,
    glossary,
    names,
    setGlossary,
    setNames,
    rememberName,
    titles,
    saveTitle,
    forgetTitle,
    captionBottom,
    captionWidth,
    captionX,
    captionPicX,
    captionPicBottom,
    captionScale,
    captionKaraoke,
    setCaptionKaraoke,
    captionRows,
    setCaptionRows,
    captionTypeface,
    setCaptionTypeface,
    captionColor,
    captionBold,
    captionItalic,
    captionBackground,
    captionBackgroundOpacity,
    captionShadow,
    captionShadowBlur,
    captionRing,
    captionRingWidth,
    captionHighlight,
    setCaptionColor,
    setCaptionBold,
    captionStroke,
    setCaptionStroke,
    setCaptionFormat,
    captionStrokeWidth,
    setCaptionStrokeWidth,
    setCaptionScale,
    setCaptionBox,
    setCaptionBottom,
    setCaptionSpot,
  }
}

/** The terms kept untranslated, from the channel's glossary as stored. */
export function termsOf(raw: unknown): string[] {
  return Array.isArray(raw) ? raw.filter((t): t is string => typeof t === 'string' && !!t) : []
}

/**
 * The names with a fixed spelling, from the channel's glossary as stored — each as it is,
 * `learned` and all: a name the translation found is marked so, and saving the list back
 * must not make it look saved by hand.
 */
export function namesOf(raw: unknown): Name[] {
  if (!Array.isArray(raw)) return []
  return raw.flatMap((t: unknown) => {
    if (!t || typeof t !== 'object') return []
    const item = t as { term?: unknown; as?: unknown }
    if (typeof item.term !== 'string' || !item.as || typeof item.as !== 'object') return []
    return [{ ...item, term: item.term, as: { ...(item.as as Record<string, string>) } } as Name]
  })
}

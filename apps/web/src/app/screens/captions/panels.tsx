/**
 * The editor's side panels and pickers: text layers, blur regions, background and framing,
 * music, caption format and languages, the export shape, the picture under a line, and the
 * channel's "keep as-is" terms. Each is opened from the inspector and mounted only while open.
 */
import { useEffect, useRef, useState } from 'react'
import { type Playhead, usePlayhead } from '../../playhead'
import { formatPosition } from '../../time'
import type {
  BlurIn,
  DubMusic,
  LanguageOut,
  StickerLayerIn,
  StickerOut,
  StyleDefaults,
  TextLayerIn,
  TextStyleOut,
  TypefaceOut,
} from '@lumina/client'
import { clampSize, SHAPES, SIZE_MAX, SIZE_MIN, SIZE_STEPS, shapeOf } from '../../data'
import type { Name } from '../../rows'
import type { SavedTitle } from '../../titles'
import { ColorPick, NONE } from '../../ColorPick'
import { useFit, usePopover } from '../../popover'
import { IconCheck, IconClose } from '../../icons'
import { MarkInstagram, MarkTikTok, MarkYouTube } from '../../brand-icons'
import {
  BOX_MAX,
  BOX_MIN,
  LayerText,
  type Look,
  PLATE_OPACITY,
  RING_WIDTH,
  SHADOW_BLUR,
  STROKE_WIDTH,
  STYLE_DEFAULTS,
  cssObject,
  plateStyle,
  ringStyle,
  shadowStyle,
  sizeOptions,
  sizeStep,
  strokeStyle,
} from './Preview'
import { type MusicPlacement } from './Timeline'
import { MAX_ZOOM, PANEL_MAX, PANEL_MIN, type PanelShows } from './model'
import { API_BASE } from '../../../api/client'
import { Select } from '../../../ui/Select'
import { MAX_STICKERS, STICKER_SIZE_MAX, STICKER_SIZE_MIN, clampStickerSize } from './stickers'

/**
 * Words that must survive translation exactly as written.
 *
 * The thing a bilingual subtitle gets wrong most often, and the reason a line ends up in two
 * scripts at once: "Computer" in a Burmese sentence stays "Computer", because that is how the
 * word is actually said — the dictionary equivalent reads as stilted or simply wrong. Product
 * names, brands, acronyms and most technical vocabulary behave the same way.
 *
 * Terms are added by selecting them in a line, which is where a creator notices the problem,
 * or by typing. Kept on the identity kit, so a channel's vocabulary is built once rather than
 * re-entered for every video.
 */
export function Glossary({
  inline = false,
  terms,
  onChange,
  names,
  onNames,
}: {
  /** Drawn in place, as a card's contents, rather than behind a button. */
  inline?: boolean
  terms: string[]
  onChange: (terms: string[]) => void
  /** Names with a fixed translation — saved from a line, listed and removed here. */
  names: Name[]
  onNames: (names: Name[]) => void
}) {
//: Opens like the ratio and style menus: over the page, closed by a click outside or Escape.
const { open, setOpen, root } = usePopover()
//: Hangs from the button's right edge, at the end of the row; opens rightward when it can't.
const fit = useFit(open, 'right')
const [draft, setDraft] = useState('')

const add = (raw: string) => {
  // Comma or newline separated, so pasting a list from somewhere else works.
  const next = raw
    .split(/[,\n]/)
    .map((t) => t.trim())
    .filter(Boolean)
  if (next.length) onChange([...terms, ...next])
  setDraft('')
}

  return (
    <div className={inline ? 'ed-gloss ed2-gloss' : 'ed-gloss'} ref={root}>
      {inline ? null : (
        <button
          className="ed-gloss-open"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          title="Words to leave untranslated"
        >
          Keep as-is{terms.length + names.length ? ` · ${terms.length + names.length}` : ''}
        </button>
      )}

      {open || inline ? (
        <div
          ref={inline ? undefined : fit.menu}
          data-side={inline ? undefined : fit.side}
          className={inline ? undefined : 'ed-gloss-panel'}
          role={inline ? 'group' : 'dialog'}
          aria-label="Words to leave untranslated"
        >
          <p>
            Left exactly as written when this is translated. Useful for technical words a
            translation would ruin — <b>Computer</b>, <b>API</b>, a product name.
          </p>

          <div className="ed-gloss-terms">
            {terms.map((t) => (
              <span key={t}>
                {t}
                <button
                  onClick={() => onChange(terms.filter((x) => x !== t))}
                  aria-label={`Stop keeping ${t}`}
                >
                  <IconClose size={13} />
                </button>
              </span>
            ))}
            {terms.length === 0 ? <em>Nothing yet.</em> : null}
          </div>

          {/*
           * Names, translated the same way in every episode.
           *
           * Added from a line rather than here — selecting the name in a translated line is
           * where its spelling is known — so this only lists and removes them.
           */}
          <p>
            Names translated the same way in every episode. Select a name in a translated line
            to add one.
          </p>
          <div className="ed-gloss-terms ed-gloss-names">
            {names.map((n) =>
              Object.entries(n.as).map(([code, spelled]) => (
                <span key={`${n.term}|${code}`}>
                  {n.term} → {spelled} <small>{code.toUpperCase()}</small>
                  <button
                    onClick={() => {
                      const { [code]: _, ...rest } = n.as
                      onNames(
                        Object.keys(rest).length
                          ? names.map((x) => (x === n ? { ...n, as: rest } : x))
                          : names.filter((x) => x !== n),
                      )
                    }}
                    aria-label={`Stop fixing how ${n.term} is translated into ${code}`}
                  >
                    <IconClose size={13} />
                  </button>
                </span>
              )),
            )}
            {names.length === 0 ? <em>None yet.</em> : null}
          </div>

          <div className="ed-gloss-add">
            <input
              value={draft}
              placeholder="Add a word…"
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') add(draft)
                if (e.key === 'Escape') setOpen(false)
              }}
              aria-label="Add a word to keep untranslated"
            />
            <button onClick={() => add(draft)} disabled={!draft.trim()}>
              Add
            </button>
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** The blur regions, listed like the text layers: shape, strength, and time on screen. */
/**
 * Whether a press or focus landed on a card's timing row. Choosing a text or a blur puts the
 * preview inside its window; from this row it must not, because "Start here" and "End here"
 * read the playhead the jump had just moved.
 */
const onTiming = (e: React.SyntheticEvent) =>
  e.target instanceof Element && e.target.closest('.ed-layer-time') !== null

export function BlurPanel({
  regions,
  chosen,
  head,
  toUpload,
  duration,
  available,
  onChoose,
  onAdd,
  onPatch,
  onRemove,
}: {
  regions: BlurIn[]
  chosen: string | null
  head: Playhead
  /** The playhead in the time of the upload on screen — a blur is timed on its upload. */
  toUpload: (ms: number) => number
  duration: number
  available: boolean
  onChoose: (id: string, jump?: boolean) => void
  onAdd: () => void
  onPatch: (id: string, patch: Partial<BlurIn>) => void
  onRemove: (id: string) => void
}) {
  //: Its "Start here" and "End here" follow the playhead, so this re-renders as it moves — only
  //: while the panel is open, and it is small.
  const at = toUpload(usePlayhead(head))
  return (
    <section className="ed-layers" aria-label="Blur parts of the video">
      <header>
        <b>Blur</b>
        <small>
          {available
            ? regions.length
              ? `${regions.length} on the video`
              : 'Hide old subtitles, logos, names'
            : 'Needs your own footage'}
        </small>
        <button type="button" onClick={onAdd} disabled={!available}>
          + Add blur
        </button>
      </header>
      {regions.map((b, i) => (
        <div
          key={b.id}
          className="ed-layer"
          data-chosen={chosen === b.id}
          onFocusCapture={(e) => onChoose(b.id, !onTiming(e))}
          onPointerDown={(e) => onChoose(b.id, !onTiming(e))}
        >
          <div className="ed-layer-tools ed-blur-tools">
            <b className="ed-blur-n">Blur {i + 1}</b>
            <BlurShapePicker value={b.shape ?? 'rect'} onChange={(shape) => onPatch(b.id, { shape })} />
            <label title="How strong the blur is">
              <small>Strength</small>
              <input
                type="range"
                min={5}
                max={100}
                step={1}
                value={b.strength ?? 40}
                onChange={(e) => onPatch(b.id, { strength: Number(e.target.value) })}
              />
            </label>
            <button type="button" className="ed-layer-del" title="Remove" onClick={() => onRemove(b.id)}>
              ×
            </button>
          </div>
          <div className="ed-layer-time ed-time-tight">
            {/* The arrow is held to the end, so a range that breaks reads start, then "→ end". */}
            <span>
              {formatPosition(b.start_ms ?? 0, true)} →{' '}
              {b.end_ms == null ? 'end' : formatPosition(b.end_ms, true)}
            </span>
            <button
              type="button"
              disabled={b.end_ms != null && at >= b.end_ms}
              onClick={() => onPatch(b.id, { start_ms: Math.round(at) })}
            >
              Start here
            </button>
            <button
              type="button"
              disabled={at <= (b.start_ms ?? 0)}
              onClick={() => onPatch(b.id, { end_ms: Math.round(Math.min(at, duration)) })}
            >
              End here
            </button>
            <button
              type="button"
              disabled={(b.start_ms ?? 0) === 0 && b.end_ms == null}
              onClick={() => onPatch(b.id, { start_ms: 0, end_ms: null })}
            >
              Whole video
            </button>
          </div>
        </div>
      ))}
    </section>
  )
}

/** A folder name read aloud: `like-subscribe-bell` is "Like · subscribe · bell". */
export const stickerKindName = (kind: string) =>
  kind
    .split('-')
    .map((w, i) => (i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w))
    .join(' · ')

/** A style's name as a word: `3d-box` is "3d box". */
const styleName = (style: string) => {
  const words = style.replace(/-/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/**
 * A sticker drawn small, cropped to the part of it that shows — the margin a downloaded
 * sticker sits in would otherwise make every one of them a speck in a box. Plays while the
 * pointer is over it, so the panel is not a wall of moving things.
 */
function StickerThumb({ sticker, px }: { sticker: StickerOut; px: number }) {
  const [x, y, w, h] = sticker.box
  const k = px / Math.max(w, h)
  const src = `${API_BASE}${sticker.url}`
  const style = {
    width: `${sticker.width * k}px`,
    height: `${sticker.height * k}px`,
    left: `${-x * k}px`,
    top: `${-y * k}px`,
  }
  return (
    <span className="ed-sticker-thumb" style={{ width: `${w * k}px`, height: `${h * k}px` }}>
      {sticker.animated ? (
        <video
          src={src}
          muted
          loop
          playsInline
          preload="metadata"
          style={style}
          onPointerEnter={(e) => void e.currentTarget.play().catch(() => {})}
          onPointerLeave={(e) => e.currentTarget.pause()}
        />
      ) : (
        <img src={src} alt="" style={style} />
      )}
    </span>
  )
}

/**
 * Stickers over the video — like, subscribe, the bell. The catalogue first, a row per kind as
 * the folder is laid out; pressing one puts it on the video at the playhead. Then the ones on
 * the video, each with when it shows, its size and whether it starts over.
 */
export function StickerPanel({
  catalogue,
  stickers,
  chosen,
  head,
  duration,
  onChoose,
  onAdd,
  onPatch,
  onRemove,
}: {
  catalogue: StickerOut[]
  stickers: StickerLayerIn[]
  chosen: string | null
  head: Playhead
  duration: number
  onChoose: (id: string, jump?: boolean) => void
  onAdd: (sticker: StickerOut) => void
  onPatch: (id: string, patch: Partial<StickerLayerIn>) => void
  onRemove: (id: string) => void
}) {
  //: As `BlurPanel`'s: its timing buttons follow the playhead while the panel is open.
  const at = usePlayhead(head)
  const full = stickers.length >= MAX_STICKERS
  const kinds = [...new Set(catalogue.map((s) => s.kind))]
  const byKey = new Map(catalogue.map((s) => [s.key, s]))
  return (
    <section className="ed-layers" aria-label="Stickers on the video">
      <header>
        <b>Stickers</b>
        <small>
          {full
            ? `${MAX_STICKERS} is the most one video can have`
            : stickers.length
              ? `${stickers.length} on the video`
              : 'Like, subscribe, the bell'}
        </small>
      </header>
      {catalogue.length ? (
        <div className="ed-sticker-shelf">
          {kinds.map((kind) => (
            <div key={kind} className="ed-sticker-kind">
              <small>{stickerKindName(kind)}</small>
              <div>
                {catalogue
                  .filter((s) => s.kind === kind)
                  .map((s) => (
                    <button
                      key={s.key}
                      type="button"
                      className="ed-sticker-pick"
                      disabled={full}
                      title={`Add ${stickerKindName(kind).toLowerCase()} (${styleName(s.style).toLowerCase()}) at the playhead`}
                      aria-label={`Add ${stickerKindName(kind)}, ${styleName(s.style)}`}
                      onClick={() => onAdd(s)}
                    >
                      <StickerThumb sticker={s} px={72} />
                      <span>{styleName(s.style)}</span>
                    </button>
                  ))}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="ed-layers-empty">No stickers are installed.</p>
      )}
      {stickers.map((l, i) => {
        const s = byKey.get(l.sticker)
        return (
          <div
            key={l.id}
            className="ed-layer"
            data-chosen={chosen === l.id}
            onFocusCapture={(e) => onChoose(l.id, !onTiming(e))}
            onPointerDown={(e) => onChoose(l.id, !onTiming(e))}
          >
            <div className="ed-layer-tools">
              <b className="ed-blur-n">
                {i + 1}. {s ? stickerKindName(s.kind) : 'Sticker no longer available'}
                {s ? <small> · {styleName(s.style)}</small> : null}
              </b>
              <button type="button" className="ed-layer-del" title="Remove" onClick={() => onRemove(l.id)}>
                ×
              </button>
            </div>
            <div className="ed-layer-time ed-time-tight">
              <span>
                {formatPosition(l.start_ms ?? 0, true)} →{' '}
                {l.end_ms == null ? 'end' : formatPosition(l.end_ms, true)}
              </span>
              <button
                type="button"
                disabled={l.end_ms != null && at >= l.end_ms}
                onClick={() => onPatch(l.id, { start_ms: Math.round(at) })}
              >
                Start here
              </button>
              <button
                type="button"
                disabled={at <= (l.start_ms ?? 0)}
                onClick={() => onPatch(l.id, { end_ms: Math.round(Math.min(at, duration)) })}
              >
                End here
              </button>
              <button
                type="button"
                disabled={(l.start_ms ?? 0) === 0 && l.end_ms == null}
                onClick={() => onPatch(l.id, { start_ms: 0, end_ms: null })}
              >
                Whole video
              </button>
            </div>
            <div className="ed-layer-tools ed-blur-tools">
              <label title="How big the sticker is">
                <small>Size</small>
                <input
                  type="range"
                  min={STICKER_SIZE_MIN}
                  max={STICKER_SIZE_MAX}
                  step={0.05}
                  value={l.size ?? 1}
                  aria-label="Sticker size"
                  onChange={(e) => onPatch(l.id, { size: clampStickerSize(Number(e.target.value)) })}
                />
              </label>
              {s?.animated ? (
                <label className="ed-sticker-loop" title="Off: it plays once and stays on its last frame">
                  <input
                    type="checkbox"
                    checked={l.loop ?? true}
                    onChange={(e) => onPatch(l.id, { loop: e.target.checked })}
                  />
                  <small>Repeat</small>
                </label>
              ) : null}
            </div>
          </div>
        )
      })}
    </section>
  )
}

/**
 * How the captions move on screen — their effect. Each is shown as a tiny caption doing it:
 * the spoken word lit among dimmed ones, or the whole line steady.
 */
const EFFECTS = [
  { id: 'karaoke', name: 'Word by word', hint: 'Each word lights up as it is spoken' },
  { id: 'still', name: 'Still', hint: 'The whole line stays still' },
]

const BLUR_SHAPES = [
  { id: 'rect', name: 'Box' },
  { id: 'rounded', name: 'Rounded' },
  { id: 'ellipse', name: 'Oval' },
] as const

type BlurShape = (typeof BLUR_SHAPES)[number]['id']

/**
 * A blur region's shape, as one control the way a look or a ratio is chosen: the current
 * shape drawn, opening the list of shapes with their names. Three buttons across the row said
 * the same thing and took most of it; the name beside the shape pushed the remove button onto
 * a row of its own.
 */
function BlurShapePicker({
  value,
  onChange,
}: {
  value: BlurShape
  onChange: (shape: BlurShape) => void
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const now = BLUR_SHAPES.find((x) => x.id === value) ?? BLUR_SHAPES[0]
  return (
    <div className="look" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Shape: ${now.name}`}
        title={`Shape: ${now.name}`}
        onClick={() => setOpen((o) => !o)}
      >
        <em>
          <i className="blur-shape" data-shape={now.id} />
        </em>
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="look-menu" role="menu" aria-label="Shape">
          {BLUR_SHAPES.map((x) => (
            <button
              key={x.id}
              type="button"
              role="menuitemradio"
              aria-checked={x.id === value}
              onClick={() => {
                onChange(x.id)
                setOpen(false)
              }}
            >
              <em>
                <i className="blur-shape" data-shape={x.id} />
              </em>
              <span>{x.name}</span>
              {x.id === value ? <IconCheck size={15} /> : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * The captions' effect, as one control: the effect now, drawn doing it with its name, opening
 * every effect with what each does. Picking one closes the list. A list rather than a row of
 * buttons so another effect is a line in `EFFECTS`, not a redesign.
 */
export function EffectPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const now = EFFECTS.find((x) => x.id === value) ?? EFFECTS[0]!
  return (
    <div className="look ed2-effect" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Effect: ${now.name}`}
        title={now.hint}
        onClick={() => setOpen((o) => !o)}
      >
        <EffectDemo id={now.id} />
        <span>{now.name}</span>
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="look-menu" role="menu" aria-label="Effect">
          {EFFECTS.map((x) => (
            <button
              key={x.id}
              type="button"
              role="menuitemradio"
              aria-checked={x.id === value}
              onClick={() => {
                onChange(x.id)
                setOpen(false)
              }}
            >
              <EffectDemo id={x.id} />
              <span>
                {x.name}
                <small>{x.hint}</small>
              </span>
              {x.id === value ? <IconCheck size={15} /> : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * "+ Add language": a menu drawn like the editor's other pickers. A native select opened the
 * browser's own list, light grey on white, in the middle of a dark panel.
 */
function LanguageAdd({
  label,
  disabled,
  languages,
  onAdd,
}: {
  label: string
  disabled: boolean
  languages: LanguageOut[]
  onAdd: (code: string) => void
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  //: The list sits in the panel's flow, often below its fold: brought up to be seen.
  useEffect(() => {
    if (open) fit.menu.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [open, fit.menu])
  return (
    <div className="look subs-add" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
      >
        <span>{label}</span>
      </button>
      {open && !disabled ? (
        <div ref={fit.menu} data-side={fit.side} className="look-menu" role="menu" aria-label="Add a language">
          {languages.map((l) => (
            <button
              key={l.code}
              type="button"
              role="menuitem"
              onClick={() => {
                onAdd(l.code)
                setOpen(false)
              }}
            >
              <span>{languageName(l, l.code)}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

function EffectDemo({ id }: { id: string }) {
  return (
    <em className="effect-demo" data-effect={id} aria-hidden="true">
      <i>Aa</i> <i>Bb</i>
    </em>
  )
}

/**
 * A slider that is sent a moment after the drag rests, as a colour is: a drag is dozens of
 * values and only the last is meant — and for captions each one redraws the preview from the
 * server's caption layout.
 */
function DraftRange({
  label,
  min,
  max,
  step,
  value,
  shown,
  onCommit,
}: {
  label: string
  min: number
  max: number
  step: number
  value: number
  shown: (v: number) => string
  onCommit: (v: number) => void
}) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  return (
    <>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={draft}
        aria-label={label}
        onChange={(e) => {
          const v = Number(e.target.value)
          setDraft(v)
          window.clearTimeout(timer.current)
          timer.current = window.setTimeout(() => onCommit(v), 150)
        }}
      />
      <small>{shown(draft)}</small>
    </>
  )
}

/** How a caption or text layer's words are drawn over its style. Null: the style's own. */
export type Format = {
  /** The preset: one of the caption or text layer looks. */
  style: string
  /** A multiplier on the base size — the same setting as A− and A+. */
  size: number
  typeface: string
  bold: boolean
  italic: boolean
  color: string | null
  background: string | null
  backgroundOpacity: number | null
  shadow: string | null
  shadowBlur: number | null
  stroke: string | null
  strokeWidth: number | null
  /** A second outline outside the first, and how far past it; null for none. */
  ring: string | null
  ringWidth: number | null
  /** The spoken word's colour in karaoke — captions only; null keeps the style's. */
  highlight?: string | null
}

/**
 * The look, font, weight, fill and outline behind one button: presets, then the basic
 * settings, in one menu.
 *
 * Presets first, because picking one is what most people do and all most people do. Picking
 * one clears any fill or outline set over the last, so it looks the way its tile shows —
 * otherwise a custom colour left from before silently repaints every preset tried after it.
 *
 * They were six controls across the row, three of them ↺ buttons, which is a lot of row for
 * settings changed once per channel. The button shows the result instead: "Aa" in the style
 * with the creator's fill and outline on it, and a dot when anything is not the style's own.
 * Captions and text layers share it so the two are styled the same way, and the rows after
 * Stroke — background, shadow — have one place to go.
 */
/**
 * Font and size, bold and italic — on the panel, above the format button, rather than inside
 * its pop-up: they are what is changed most, and the pop-up made every change of font a trip
 * past every preset. Captions and text layers share it as they share the pop-up.
 *
 * The size as a stepper: − and + either side of the number, a tenth at a time as A− and A+
 * always stepped; the number is the same setting, read and set as a size (12 is 1×), so the
 * three always agree.
 */
export function FormatBasics({
  value,
  typefaces,
  sizes,
  onChange,
  noun,
  sizeLabel,
}: {
  value: Pick<Format, 'size' | 'typeface' | 'bold' | 'italic'>
  typefaces: TypefaceOut[]
  /** The smallest and largest multiplier this kind of text allows. */
  sizes: [number, number]
  onChange: (patch: Partial<Format>) => void
  /** What the text is, for the buttons' names: "Smaller captions", "Bigger text". */
  noun: string
  /** The size group's name: "Caption size", "Text size". */
  sizeLabel: string
}) {
  const step = (by: number) => onChange({ size: Math.round((value.size + by) * 10) / 10 })
  return (
    <div className="fmt-basics">
      {/*
       * Bold and italic with the font they style, so neither row runs past a narrow card:
       * all five controls in one row wrapped italic onto a line of its own.
       */}
      <div className="fmt-row">
        <span>Font</span>
        <Select
          className="ed-sel ed-layer-font"
          label="Font"
          value={value.typeface}
          groups={[
            {
              choices: (typefaces.length ? typefaces : [{ id: 'sans', name: 'Sans' }]).map((t) => ({
                value: t.id,
                label: t.name,
              })),
            },
          ]}
          onChange={(typeface) => onChange({ typeface })}
        />
        <button
          type="button"
          className="fmt-bold"
          aria-pressed={value.bold}
          title="Bold"
          onClick={() => onChange({ bold: !value.bold })}
        >
          <b>B</b>
        </button>
        {/*
         * Slanted by the browser where the face has no italic of its own — which is every
         * Burmese and Thai face here. Drawn the same way in the export, which is Chromium.
         */}
        <button
          type="button"
          className="fmt-bold"
          aria-pressed={value.italic}
          title="Italic"
          onClick={() => onChange({ italic: !value.italic })}
        >
          <i>I</i>
        </button>
      </div>
      <div className="fmt-row">
        <span>Size</span>
        <span className="ed-size" role="group" aria-label={sizeLabel}>
          <button
            type="button"
            onClick={() => step(-0.1)}
            disabled={value.size <= sizes[0]}
            aria-label={`Smaller ${noun}`}
          >
            −
          </button>
          <Select
            className="ed-sel fmt-size"
            label="Size"
            value={String(sizeStep(value.size))}
            groups={[
              {
                choices: sizeOptions(sizes, value.size).map((n) => ({
                  value: String(n),
                  label: n % 1 ? n.toFixed(1) : String(n),
                })),
              },
            ]}
            onChange={(n) => onChange({ size: Number(n) / SIZE_STEPS })}
          />
          <button
            type="button"
            onClick={() => step(0.1)}
            disabled={value.size >= sizes[1]}
            aria-label={`Bigger ${noun}`}
          >
            +
          </button>
        </span>
      </div>
    </div>
  )
}

export function FormatPicker({
  label,
  value,
  looks,
  effect,
  onChange,
  inline = false,
}: {
  label: string
  value: Format
  /** Every preset, each drawn as it burns in. */
  looks: Look[]
  /** How the words move — captions only; a text layer is drawn whole. */
  effect?: { value: string; onChange: (id: string) => void }
  onChange: (patch: Partial<Format>) => void
  /**
   * Open in place, at the card's full width, pushing what is below down — for the narrow
   * inspector, where a floating menu sized for a wide row ran past its edge and over the next
   * card.
   */
  inline?: boolean
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)

  const preset = looks.find((x) => x.id === value.style) ?? looks[0]
  const sample = preset?.style ?? {}
  const own = Boolean(
    value.color ||
      value.stroke ||
      value.strokeWidth ||
      value.background ||
      value.backgroundOpacity != null ||
      value.shadow ||
      value.shadowBlur != null ||
      value.ring ||
      value.ringWidth ||
      value.highlight,
  )
  /*
   * What each row shows: the creator's own setting, else the preset's — so switching preset
   * moves every row, not only Fill and Stroke. The rows used to fall back to a fixed white
   * outline, black plate and black shadow whatever the preset drew, and starting a plate's
   * opacity or a glow's blur from those turned the preset's own colour black.
   */
  const base: StyleDefaults = preset?.defaults ?? {}
  const fill = value.color ?? base.color ?? '#ffffff'
  const stroke = value.stroke ?? base.stroke ?? NONE
  const background = value.background ?? base.background ?? NONE
  const shadow = value.shadow ?? base.shadow ?? NONE
  const look: Record<string, string | number> = {
    ...sample,
    ...(value.color ? { color: value.color } : {}),
    ...(value.bold ? { fontWeight: '900' } : {}),
    ...(value.italic ? { fontStyle: 'italic' } : {}),
    ...strokeStyle(value.stroke, value.strokeWidth, 0.6),
    ...plateStyle(value.background, value.backgroundOpacity, sample, base),
    ...shadowStyle(value.shadow, value.shadowBlur, sample),
    ...ringStyle(value.ring, value.ringWidth, value.stroke, value.strokeWidth, base),
  }

  return (
    <div className={inline ? 'look fmt fmt-inline' : 'look fmt'} ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={label}
        title={label}
        onClick={() => setOpen((o) => !o)}
      >
        {/* `data-t`: the copy a second outline is drawn from, as on the video. */}
        <em style={look} data-t="Aa">
          Aa
        </em>
        <span>{preset?.name ?? 'Format'}</span>
        {inline ? <small>{open ? 'Done' : 'Change'}</small> : null}
        {own || value.bold || value.italic ? <i className="fmt-dot" aria-hidden /> : null}
      </button>
      {open ? (
        <div
          ref={inline ? undefined : fit.menu}
          data-side={fit.side}
          className="look-menu fmt-menu"
          role="dialog"
          aria-label={label}
        >
          <b className="fmt-title">Presets</b>
          <div className="fmt-presets" role="radiogroup" aria-label="Presets">
            {looks.map((x) => (
              <button
                key={x.id}
                type="button"
                role="radio"
                aria-checked={x.id === value.style}
                title={x.name}
                onClick={() =>
                  onChange({ style: x.id, ...STYLE_DEFAULTS })
                }
              >
                <em style={x.style}>Aa</em>
                <span>{x.name}</span>
              </button>
            ))}
          </div>

          {effect ? (
            <>
              <b className="fmt-title fmt-rule">Effect</b>
              <div className="fmt-presets fmt-effects" role="radiogroup" aria-label="Effect">
                {EFFECTS.map((x) => (
                  <button
                    key={x.id}
                    type="button"
                    role="radio"
                    aria-checked={x.id === effect.value}
                    title={x.hint}
                    onClick={() => effect.onChange(x.id)}
                  >
                    <EffectDemo id={x.id} />
                    <span>{x.name}</span>
                  </button>
                ))}
              </div>
            </>
          ) : null}

          {/* Font, size, bold and italic are on the panel, above this button (`FormatBasics`). */}
          <div className="fmt-head">
            <b>Style</b>
            <button
              type="button"
              title="The style's own fill, outlines, background, shadow and spoken word"
              aria-label="Reset to the style's own fill, outlines, background, shadow and spoken word"
              disabled={!own}
              onClick={() => onChange(STYLE_DEFAULTS)}
            >
              ↺
            </button>
          </div>
          <div className="fmt-row">
            <span>Fill</span>
            <ColorPick label="Fill colour" align="left" value={fill} onChange={(color) => onChange({ color })} />
          </div>
          <div className="fmt-row">
            <span>Stroke</span>
            <ColorPick
              label="Outline colour"
              align="left"
              none
              value={stroke}
              onChange={(stroke) => onChange({ stroke })}
            />
            <DraftRange
              label="Outline thickness"
              min={0.02}
              max={0.4}
              step={0.005}
              //: Starts where the preset's own outline is — Violet halo's is .3 — so the first
              //: touch adjusts it rather than snapping it down to the usual .055.
              value={value.strokeWidth ?? base.stroke_width ?? STROKE_WIDTH}
              shown={(w) => w.toFixed(3)}
              //: A thickness alone does nothing where there is no outline: start one in white.
              onCommit={(strokeWidth) =>
                onChange({ strokeWidth, ...(stroke === NONE ? { stroke: '#ffffff' } : {}) })
              }
            />
          </div>
          {/*
           * A second outline outside the first — the fansub look of a thin colour inside a
           * thick white. "None" removes it; its thickness alone starts one in white.
           */}
          <div className="fmt-row">
            <span>Outline 2</span>
            <ColorPick
              label="Second outline colour"
              align="left"
              none
              value={value.ring ?? NONE}
              onChange={(ring) => onChange({ ring: ring === NONE ? null : ring })}
            />
            <DraftRange
              label="Second outline thickness"
              min={0.02}
              max={0.3}
              step={0.005}
              value={value.ringWidth ?? RING_WIDTH}
              shown={(w) => w.toFixed(3)}
              onCommit={(ringWidth) =>
                onChange({ ringWidth, ...(value.ring ? {} : { ring: '#ffffff' }) })
              }
            />
          </div>
          {/* The word being said, in karaoke — captions only, and only while words light up. */}
          {effect?.value === 'karaoke' ? (
            <div className="fmt-row">
              <span>Spoken word</span>
              <ColorPick
                label="Spoken word colour"
                align="left"
                value={value.highlight ?? base.highlight ?? fill}
                onChange={(highlight) => onChange({ highlight })}
              />
            </div>
          ) : null}
          {/* A plate behind the words, see-through by the slider. */}
          <div className="fmt-row">
            <span>Background</span>
            <ColorPick
              label="Background colour"
              align="left"
              none
              value={background}
              onChange={(background) => onChange({ background })}
            />
            <DraftRange
              label="Background opacity"
              min={0}
              max={1}
              step={0.05}
              value={value.backgroundOpacity ?? base.background_opacity ?? PLATE_OPACITY}
              shown={(a) => `${Math.round(a * 100)}%`}
              onCommit={(backgroundOpacity) =>
                onChange({
                  backgroundOpacity,
                  // Opacity needs a colour to apply to: the preset's plate, else black.
                  background: background === NONE ? '#000000' : background,
                })
              }
            />
          </div>
          <div className="fmt-row">
            <span>Shadow</span>
            <ColorPick
              label="Shadow colour"
              align="left"
              none
              value={shadow}
              onChange={(shadow) => onChange({ shadow })}
            />
            <DraftRange
              label="Shadow blur"
              min={0}
              max={1}
              step={0.05}
              value={value.shadowBlur ?? base.shadow_blur ?? SHADOW_BLUR}
              shown={(b) => b.toFixed(2)}
              onCommit={(shadowBlur) =>
                onChange({
                  shadowBlur,
                  // Blur needs a colour: the preset's glow or shadow, else black.
                  shadow: shadow === NONE ? '#000000' : shadow,
                })
              }
            />
          </div>
        </div>
      ) : null}
    </div>
  )
}

/** Burnt-in languages, at most: past three the stack covers more picture than it explains. */
export const MAX_TRACKS = 3

/** A language as a person reads it: its own name, and the English one where they differ. */
export function languageName(l: LanguageOut | undefined, code: string): string {
  if (!l) return code.toUpperCase()
  //: The name, and the English one only where it says something new — not "English · English".
  return l.name === l.english ? l.name : `${l.name} · ${l.english}`
}

/**
 * Every language burnt onto the video, in order, as one menu.
 *
 * The first is the main caption, drawn large; the others stack under it, smaller. ↑ and ↓
 * change which is main. The main one cannot be removed, only moved — put another language
 * first, and the old main is an ordinary track that can go. The server holds the same rule.
 *
 * Each change sends the whole list (`PUT /projects/{id}/tracks`): the remove-then-add this
 * replaced raced, and switching languages twice left three on the video.
 */
export function SubtitlesPicker({
  inline = false,
  tracks,
  languages,
  busy,
  problem,
  onChange,
  original,
}: {
  /** Drawn in place, as a card's contents, rather than behind a button. */
  inline?: boolean
  tracks: string[]
  languages: LanguageOut[]
  busy: boolean
  problem: string | null
  onChange: (languages: string[]) => void
  /**
   * The language the video was spoken in, shown under each line for checking — on a
   * translation only. Off by default would halve the lines that fit on screen; it earns its
   * place when checking a translation you cannot read back. A whole-file switch: *which*
   * language each line shows in is decided on the line itself (the tag in `Row`).
   */
  original: { code: string; on: boolean; onToggle: () => void } | null
}) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const byCode = (code: string) => languages.find((l) => l.code === code)
  const move = (i: number, by: -1 | 1) => {
    const next = [...tracks]
    const [it] = next.splice(i, 1)
    next.splice(i + by, 0, it!)
    onChange(next)
  }
  const addable = languages.filter((l) => !tracks.includes(l.code))

  return (
    <div className={inline ? 'subs ed2-subs' : 'look subs'} ref={root}>
      {inline ? null : (
        <button
          type="button"
          className="look-now"
          aria-haspopup="dialog"
          aria-expanded={open}
          title="Subtitles on the video"
          onClick={() => setOpen((o) => !o)}
        >
          <span>{busy ? 'Translating…' : tracks.map((c) => c.toUpperCase()).join(' + ')}</span>
        </button>
      )}
      {open || inline ? (
        <div
          ref={inline ? undefined : fit.menu}
          data-side={inline ? undefined : fit.side}
          className={inline ? 'subs-menu' : 'look-menu subs-menu'}
          role={inline ? 'group' : 'dialog'}
          aria-label="Subtitles on the video"
        >
          {inline ? null : <b className="fmt-title">Subtitles on the video</b>}
          <ol className="subs-list">
            {tracks.map((code, i) => (
              <li key={code} data-main={i === 0}>
                <span className="subs-n">{i + 1}</span>
                <span className="subs-name" lang={code}>
                  {languageName(byCode(code), code)}
                </span>
                {i === 0 ? <small>main</small> : null}
                <span className="subs-acts">
                  <button
                    type="button"
                    disabled={busy || i === 0}
                    aria-label={`Move ${code} up`}
                    title={i === 1 ? 'Make this the main caption' : 'Move up'}
                    onClick={() => move(i, -1)}
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    disabled={busy || i === tracks.length - 1}
                    aria-label={`Move ${code} down`}
                    title="Move down"
                    onClick={() => move(i, 1)}
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    disabled={busy || i === 0}
                    aria-label={`Remove ${code}`}
                    title={
                      i === 0
                        ? "The main caption can't be removed — move another language first"
                        : 'Remove'
                    }
                    onClick={() => onChange(tracks.filter((c) => c !== code))}
                  >
                    ×
                  </button>
                </span>
              </li>
            ))}
          </ol>
          <LanguageAdd
            label={tracks.length >= MAX_TRACKS ? `${MAX_TRACKS} languages at most` : '+ Add language'}
            disabled={busy || tracks.length >= MAX_TRACKS || addable.length === 0}
            languages={addable}
            onAdd={(code) => onChange([...tracks, code])}
          />
          {busy ? <small className="subs-note">Translating the captions…</small> : null}
          {problem ? <small className="subs-note subs-problem">{problem}</small> : null}
          {original ? (
            <div className="subs-original">
              <span>
                Show original
                <small>
                  {languageName(byCode(original.code), original.code)} under each line, for
                  checking. Never burnt in.
                </small>
              </span>
              <button
                type="button"
                role="switch"
                className="subs-switch"
                aria-checked={original.on}
                aria-label="Show original under each line"
                onClick={original.onToggle}
              >
                <i />
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/**
 * The Background panel's controls, as the editor had them before its redesign: two choices that
 * do not touch each other — Fit or Fill sets the zoom; Blur or Colour sets what fills around a
 * fitted picture — then the colour and the zoom itself.
 */
export type FramingControls = {
  /** The whole picture shows (zoom 1). */
  fit: boolean
  /** The picture just covers the frame. Between fit and fill, neither is lit. */
  fill: boolean
  /** Nothing shows around the picture — filled or zoomed past it — so the background is moot. */
  covered: boolean
  background: 'blur' | 'color' | 'image'
  /** The picture behind the footage when the background is one: an upload's id. */
  backgroundImage: string | null
  colour: string
  /** How blurred the backdrop is, 0–100. */
  blur: number
  /** How much darker the backdrop is, 0–100. */
  dim: number
  /** The picture as a card: its glow and border, 0–100, and the border's colour. */
  glow: number
  border: number
  borderColor: string
  zoom: number
  /** Mirrored left to right. */
  flip: boolean
  onFlip: (flip: boolean) => void
  onFit: () => void
  onFill: () => void
  onBackground: (background: 'blur' | 'color' | 'image') => void
  /** A picture behind the footage — which makes it the background — or none, to take it off. */
  onBackgroundImage: (id: string | null) => void
  /** Images already in the creator's videos, to put here again in one press, and where each
   *  one's thumbnail is loaded from — given by the screen, which has the projects. */
  yourImages?: string[]
  imageUrl?: (assetId: string) => string
  /** The picture stretched to the space around the video rather than cropped to cover it. */
  imageStretch: boolean
  onImageStretch: (stretch: boolean) => void
  onColour: (colour: string) => void
  onBlur: (blur: number) => void
  onDim: (dim: number) => void
  onGlow: (glow: number) => void
  onBorder: (border: number) => void
  onBorderColor: (colour: string) => void
  onZoom: (zoom: number) => void
  /** Three panels: the same moment above and below the picture, each zoomed on its own. */
  panels: boolean
  /** Each side panel's percent of the frame's height. */
  panelSize: number
  topZoom: number
  bottomZoom: number
  onPanels: (panels: boolean) => void
  onPanelSize: (size: number) => void
  onTopZoom: (zoom: number) => void
  onBottomZoom: (zoom: number) => void
  /** A picture in a side panel in place of the footage: its asset id, or none. */
  topShows: PanelShows
  bottomShows: PanelShows
  /** A picture for a side panel, or none for the video's same moment. */
  onPanelImage: (which: 'top' | 'bottom', id: string | null) => void
  /** Nothing in a side panel: the background's colour. */
  onPanelNone: (which: 'top' | 'bottom') => void
  /** Upload a picture for a side panel or the background — given by the screen, which owns
   *  the upload. */
  onPanelFile?: (which: PictureSlot, file: File) => void
  /** Whose picture is going up now, and what went wrong with the last one. */
  panelUploading?: PictureSlot | null
  panelProblem?: string | null
  panelProblemAt?: PictureSlot | null
}

//: How many of the creator's images the Background offers at once: the latest used. The
//: rest are in the Library's Images.
const YOUR_IMAGES = 8

/** Where an uploaded picture goes: a side panel, behind the footage, or over it all. */
export type PictureSlot = 'top' | 'bottom' | 'background'

/**
 * One side panel of three: nothing but the background's colour, the video's same moment, or
 * a picture the creator uploads — a title, the channel's banner — and how far the video or
 * picture is zoomed. Choosing Picture asks for the file; choosing it again changes it.
 */
function PanelSide({ framing, which }: { framing: FramingControls; which: 'top' | 'bottom' }) {
  const name = which === 'top' ? 'Top' : 'Bottom'
  const shows = which === 'top' ? framing.topShows : framing.bottomShows
  const zoom = which === 'top' ? framing.topZoom : framing.bottomZoom
  const uploading = framing.panelUploading === which
  return (
    <>
      <div className="ed2-shape-row">
        <small>{name}</small>
        <div className="ed2-seg" role="radiogroup" aria-label={`What the ${which} panel shows`}>
          <button
            type="button"
            role="radio"
            aria-checked={shows === 'none'}
            title="Nothing — the background's colour"
            onClick={() => framing.onPanelNone(which)}
          >
            None
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={shows === 'video'}
            title="The same moment of the video"
            onClick={() => framing.onPanelImage(which, null)}
          >
            Video
          </button>
          <label
            role="radio"
            aria-checked={shows === 'picture'}
            title={shows === 'picture' ? 'Choose another image' : 'An image of your own'}
            data-busy={uploading || undefined}
          >
            {uploading ? 'Adding…' : shows === 'picture' ? 'Image ✎' : 'Image'}
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              hidden
              disabled={uploading || !framing.onPanelFile}
              aria-label={`An image for the ${which} panel`}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) framing.onPanelFile?.(which, file)
                e.target.value = ''
              }}
            />
          </label>
        </div>
      </div>
      {shows === 'none' ? null : (
        <div className="ed2-shape-row">
          <small>Zoom</small>
          <input
            type="range"
            min={1}
            max={MAX_ZOOM}
            step={0.05}
            value={zoom}
            aria-label={`Zoom the ${which} panel`}
            onChange={(e) => (which === 'top' ? framing.onTopZoom : framing.onBottomZoom)(Number(e.target.value))}
          />
          <small className="ed2-bg-num">{zoom.toFixed(1)}×</small>
        </div>
      )}
    </>
  )
}

/** The small glyph under a ratio, for the shapes known by where they are posted. */
const SHAPE_MARK: Record<string, (p: { size?: number }) => React.ReactNode> = {
  '9:16': MarkTikTok,
  '1:1': MarkInstagram,
  '16:9': MarkYouTube,
}

/**
 * The export's shape, as CapCut draws its ratio button: a small tile with the shape outlined,
 * the ratio under it — "Original" over a dashed outline while it is the footage's own — and, for a
 * shape known by where it is posted, that platform's glyph. Small, so it fits the corner beside
 * the picture it floats over; it opens every shape with where each is posted. How the picture
 * sits in the shape, and what fills around it, is the Background panel's.
 */
export function ShapePicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { open, setOpen, root } = usePopover()
  const fit = useFit(open)
  const now = shapeOf(value)
  const original = now.ratio === null
  const Mark = SHAPE_MARK[value]
  return (
    <div className="ed2-shape" ref={root}>
      <button
        type="button"
        className="ed2-ratio"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Shape: ${original ? 'original' : value}`}
        title={original ? 'Shape: as it was filmed' : `Shape: ${value} — ${now.where}`}
        onClick={() => setOpen((o) => !o)}
      >
        {/* The outline sized from the shape's own drawing, so it is the same in every tile. */}
        <i
          className="ratio-icon"
          data-original={original || undefined}
          style={original ? { width: 14, height: 14 } : { width: now.w * 0.55, height: now.h * 0.55 }}
        />
        <span>{original ? 'Original' : value}</span>
        {Mark ? <Mark size={11} /> : null}
      </button>
      {open ? (
        <div ref={fit.menu} data-side={fit.side} className="ed2-shape-menu" role="menu" aria-label="Shape">
          {SHAPES.map((x) => (
            <button
              key={x.id}
              type="button"
              role="menuitemradio"
              aria-checked={x.id === value}
              onClick={() => {
                onChange(x.id)
                setOpen(false)
              }}
            >
              <i className="ratio-icon" data-original={x.ratio === null || undefined} style={{ width: x.w * 0.6, height: x.h * 0.6 }} />
              <b>{x.ratio === null ? 'Original' : x.name}</b>
              <small>{x.where}</small>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * What surrounds the picture in the shape being exported, and how the picture sits in it:
 * covering the frame, or the whole picture over blurred footage or a colour. Saved per shape,
 * so it says which shape it is for. In the original shape — or any shape the picture already
 * is — the picture is its own frame, so there is nothing around it to set.
 */
export function BackgroundPanel({
  shape,
  framing,
  exact,
}: {
  shape: string
  framing: FramingControls | null
  /** The picture is already this shape. */
  exact: boolean
}) {
  const own = shapeOf(shape)
  if (!framing) {
    return (
      <section className="ed2-shape-fit" aria-label="Background">
        <small className="ed2-shape-note">The background goes around the picture, so it needs a picture first.</small>
      </section>
    )
  }
  //: In its original shape — or one it already is — the picture fills the frame at zoom 1:
  //: nothing shows around it, but it can still be zoomed in, moved and cropped.
  const ownFrame = own.ratio === null || exact
  //: Nothing to see behind a picture that covers the frame.
  const backgroundOff = framing.covered
  return (
    <section className="ed2-shape-fit" aria-label="Background">
      <small className="ed2-shape-note">
        For <b>{own.ratio === null ? 'Original' : own.name}</b> · {own.ratio === null ? 'as it was filmed' : own.where}
      </small>
      {/*
       * Zoom, with its two marks: Fit shows the whole picture with a background around it,
       * Fill covers the frame. Between them, neither is lit.
       */}
      <div className="ed2-bg-part">
        <b className="ed2-bg-head">Zoom</b>
        <div className="ed2-seg" role="radiogroup" aria-label="How the picture sits">
          <button
            type="button"
            role="radio"
            aria-checked={framing.fit}
            title="The whole picture, with a background around it"
            onClick={framing.onFit}
          >
            Fit
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={framing.fill}
            title="Cover the frame — the edges are cropped"
            onClick={framing.onFill}
          >
            Fill
          </button>
        </div>
        <div className="ed2-shape-row">
          <input
            type="range"
            min={1}
            max={MAX_ZOOM}
            step={0.05}
            value={framing.zoom}
            aria-label="Zoom the picture"
            onChange={(e) => framing.onZoom(Number(e.target.value))}
          />
          <small className="ed2-bg-num">{framing.zoom.toFixed(1)}×</small>
        </div>
        <small className="ed2-shape-note">Drag the picture to move it; scroll over it to zoom.</small>
      </div>
      {/* Layout: the picture alone, or three panels — the same moment above and below it, each
          zoomed and moved on its own by dragging and scrolling over it. */}
      <div className="ed2-bg-part">
        <b className="ed2-bg-head">Layout</b>
        <div className="ed2-seg" role="radiogroup" aria-label="Layout">
          <button
            type="button"
            role="radio"
            aria-checked={!framing.panels}
            title="The picture alone"
            onClick={() => framing.onPanels(false)}
          >
            One
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={framing.panels}
            title="The same moment above and below the picture"
            onClick={() => framing.onPanels(true)}
          >
            Three panels
          </button>
        </div>
        {framing.panels ? (
          <>
            <div className="ed2-shape-row">
              <small>Height</small>
              <input
                type="range"
                min={PANEL_MIN}
                max={PANEL_MAX}
                step={1}
                value={framing.panelSize}
                aria-label="How tall the top and bottom panels are"
                onChange={(e) => framing.onPanelSize(Number(e.target.value))}
              />
              <small className="ed2-bg-num">{Math.round(framing.panelSize)}%</small>
            </div>
            <PanelSide framing={framing} which="top" />
            <PanelSide framing={framing} which="bottom" />
            {framing.panelProblem && (framing.panelProblemAt === 'top' || framing.panelProblemAt === 'bottom') ? (
              <small className="ed2-shape-note" role="alert" data-bad>
                {framing.panelProblem}
              </small>
            ) : null}
            <small className="ed2-shape-note">Drag a panel to choose what it shows; scroll over it to zoom.</small>
          </>
        ) : null}
      </div>
      {/* Mirror: the footage turned left to right — captions, text and stickers stay readable. */}
      <div className="ed2-bg-part">
        <b className="ed2-bg-head">Mirror</b>
        <div className="ed2-seg" role="radiogroup" aria-label="Mirror the picture">
          <button
            type="button"
            role="radio"
            aria-checked={!framing.flip}
            title="The picture as it was filmed"
            onClick={() => framing.onFlip(false)}
          >
            As filmed
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={framing.flip}
            title="Turned left to right — the text over it is not"
            onClick={() => framing.onFlip(true)}
          >
            Mirrored
          </button>
        </div>
      </div>
      {/*
       * What fills around a fitted picture, as two tabs: blurred footage, as blurred as chosen,
       * or a colour — black unless another is picked. The tab open is the background used, and
       * choosing one leaves the zoom alone. Nothing to choose while the picture covers the
       * frame.
       */}
      <div className="ed2-bg-part" data-off={backgroundOff || undefined}>
        <b className="ed2-bg-head">Background</b>
        <div className="ed2-seg ed2-bg-tabs" role="tablist" aria-label="Background">
          {(
            [
              ['blur', 'Blur'],
              ['color', 'Colour'],
              ['image', 'Image'],
            ] as const
          ).map(([id, name]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`bg-tab-${id}`}
              aria-selected={framing.background === id}
              aria-controls="bg-tab-panel"
              disabled={framing.covered}
              onClick={() => framing.onBackground(id)}
            >
              {name}
            </button>
          ))}
        </div>
        <div
          className="ed2-shape-row"
          role="tabpanel"
          id="bg-tab-panel"
          aria-labelledby={`bg-tab-${framing.background}`}
        >
          {framing.background === 'blur' ? (
            <>
              <small>Amount</small>
              <input
                type="range"
                min={0}
                max={100}
                step={1}
                value={framing.blur}
                disabled={framing.covered}
                aria-label="How blurred the background is"
                onChange={(e) => framing.onBlur(Number(e.target.value))}
              />
              <small className="ed2-bg-num">{Math.round(framing.blur)}</small>
            </>
          ) : framing.background === 'image' ? (
            <>
              {/* A picture of the creator's own behind the video, never mirrored. Chosen here,
                  changed by choosing again, and taken off with Remove. */}
              <small>Image</small>
              <label
                className="ed2-bg-pick"
                data-busy={framing.panelUploading === 'background' || undefined}
                data-off={framing.covered || undefined}
              >
                {framing.panelUploading === 'background'
                  ? 'Adding…'
                  : framing.backgroundImage
                    ? 'Change'
                    : 'Choose image'}
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  hidden
                  disabled={framing.covered || framing.panelUploading === 'background' || !framing.onPanelFile}
                  aria-label="An image for the background"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (file) framing.onPanelFile?.('background', file)
                    e.target.value = ''
                  }}
                />
              </label>
              {framing.backgroundImage ? (
                <button
                  type="button"
                  className="ed2-bg-pick"
                  disabled={framing.covered}
                  onClick={() => framing.onBackgroundImage(null)}
                >
                  Remove
                </button>
              ) : null}
            </>
          ) : (
            <>
              <small>Colour</small>
              <ColorPick
                label="Background colour"
                align="left"
                disabled={framing.covered}
                value={framing.colour}
                onChange={framing.onColour}
              />
              <small className="ed2-bg-num">{framing.colour.toUpperCase()}</small>
            </>
          )}
        </div>
        {/* A row of its own, as Amount has: side by side they ran past the panel's edge.
            Down to Amount 0 the backdrop is the footage itself, zoomed in and sharp; darker,
            the picture stands out from it. */}
        {framing.background === 'blur' ? (
          <div className="ed2-shape-row">
            <small>Darkness</small>
            <input
              type="range"
              min={0}
              max={100}
              step={1}
              value={framing.dim}
              disabled={framing.covered}
              aria-label="How much darker the background is"
              onChange={(e) => framing.onDim(Number(e.target.value))}
            />
            <small className="ed2-bg-num">{Math.round(framing.dim)}</small>
          </div>
        ) : null}
        {/* Images already in the creator's videos — put here again in one press, with no
            file to find and nothing uploaded: Episode 8 takes Episode 7's background. */}
        {framing.background === 'image' && framing.yourImages?.length && framing.imageUrl ? (
          <div className="ed2-shape-row ed2-your-images">
            <small>Yours</small>
            <div className="ed2-image-row" role="group" aria-label="Your images">
              {framing.yourImages.slice(0, YOUR_IMAGES).map((id) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={framing.backgroundImage === id}
                  aria-label={framing.backgroundImage === id ? 'Your image, in use' : 'Use this image'}
                  disabled={framing.covered}
                  onClick={() => framing.onBackgroundImage(id)}
                >
                  <img src={framing.imageUrl!(id)} alt="" loading="lazy" draggable={false} />
                </button>
              ))}
            </div>
          </div>
        ) : null}
        {/* How the picture fills the space around the video: cropped to cover it, never
            squashed, or stretched to it — for a picture made at this size. */}
        {framing.background === 'image' && framing.backgroundImage ? (
          <div className="ed2-shape-row">
            <small>Fit</small>
            <div className="ed2-seg" role="radiogroup" aria-label="How the image fits">
              <button
                type="button"
                role="radio"
                aria-checked={!framing.imageStretch}
                title="Cropped to fill the space, never squashed"
                disabled={framing.covered}
                onClick={() => framing.onImageStretch(false)}
              >
                Crop
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={framing.imageStretch}
                title="Stretched to the space — for an image made at this size"
                disabled={framing.covered}
                onClick={() => framing.onImageStretch(true)}
              >
                Stretch
              </button>
            </div>
          </div>
        ) : null}
        {framing.background === 'image' && framing.panelProblem && framing.panelProblemAt === 'background' ? (
          <small className="ed2-shape-note" role="alert" data-bad>
            {framing.panelProblem}
          </small>
        ) : null}
        {framing.covered ? (
          <small className="ed2-shape-note">
            {ownFrame
              ? 'The video is this shape already, so nothing shows around it. A background shows in a shape it is not — TikTok, Instagram or YouTube.'
              : 'The picture covers the frame, so nothing shows around it.'}
          </small>
        ) : null}
      </div>
      {/* The picture as a card on any background: a glow of its own colours past its edges,
          and a border round it. Nothing to see while the picture covers the frame. */}
      <div className="ed2-bg-part" data-off={framing.covered || undefined}>
        <b className="ed2-bg-head">Card</b>
        <div className="ed2-shape-row">
          <small>Glow</small>
          <input
            type="range"
            min={0}
            max={100}
            step={1}
            value={framing.glow}
            disabled={framing.covered}
            aria-label="How far the picture's glow spreads"
            onChange={(e) => framing.onGlow(Number(e.target.value))}
          />
          <small className="ed2-bg-num">{Math.round(framing.glow)}</small>
        </div>
        <div className="ed2-shape-row">
          <small>Border</small>
          <input
            type="range"
            min={0}
            max={100}
            step={1}
            value={framing.border}
            disabled={framing.covered}
            aria-label="How thick the border is"
            onChange={(e) => framing.onBorder(Number(e.target.value))}
          />
          <ColorPick
            label="Border colour"
            align="left"
            disabled={framing.covered}
            value={framing.borderColor}
            onChange={framing.onBorderColor}
          />
        </div>
      </div>
    </section>
  )
}

/**
 * "Always translate it as…": the selected words' spelling in the language they are translated
 * into, kept for this video and every later one. A button until it is asked for.
 */
export function NameAs({
  language,
  onSave,
  open = false,
}: {
  language: string
  onSave: (spelled: string) => void
  /** Start with the box open and focused — when "Translate as…" was the tap that got here. */
  open?: boolean
}) {
  const [draft, setDraft] = useState<string | null>(open ? '' : null)
  if (draft === null) {
    return (
      <button type="button" className="btn sm" onClick={() => setDraft('')}>
        Always translate it as…
      </button>
    )
  }
  return (
    <form
      className="ed2-name"
      onSubmit={(e) => {
        e.preventDefault()
        if (draft.trim()) onSave(draft.trim())
      }}
    >
      <input
        autoFocus
        value={draft}
        placeholder={`In ${language}`}
        aria-label={`The spelling in ${language}`}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setDraft(null)
        }}
      />
      <button type="submit" className="btn sm" disabled={!draft.trim()}>
        Save
      </button>
    </form>
  )
}

/**
 * How wide the caption's lines may run, as a slider: moved freely and saved once let go — the
 * channel saves each change, and a save per pixel of a drag would queue dozens.
 */
export function CaptionWidth({ value, onCommit }: { value: number; onCommit: (width: number) => void }) {
  const [draft, setDraft] = useState<number | null>(null)
  useEffect(() => setDraft(null), [value])
  const shown = draft ?? value
  const commit = () => {
    if (draft != null && Math.abs(draft - value) > 0.004) onCommit(draft)
  }
  return (
    <span className="ed-size ed-cap-width">
      <input
        type="range"
        min={BOX_MIN}
        max={BOX_MAX}
        step={0.01}
        value={shown}
        aria-label="How wide the caption may run before it wraps"
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={commit}
        onKeyUp={commit}
        onBlur={commit}
      />
      <small className="ed-layer-size">{Math.round(shown * 100)}%</small>
    </span>
  )
}

/**
 * The channel's saved titles, as a dropdown on its own row under the panel's header — opened
 * like the style picker, so the panel stays the same size however many are saved — each put
 * on this video in one press (`app/titles`).
 */
function TitlePicker({
  titles,
  onUse,
  onForget,
}: {
  titles: SavedTitle[]
  onUse: (t: SavedTitle) => void
  onForget: (id: string) => void
}) {
  const { open, setOpen, root } = usePopover()
  if (!titles.length) return null
  return (
    <div className="look ed-titles-pick" ref={root}>
      <button
        type="button"
        className="look-now"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span>Saved titles · {titles.length}</span>
      </button>
      {open ? (
        <div className="look-menu ed-titles" role="group" aria-label="Saved titles">
          {titles.map((t) => (
            <div key={t.id} className="ed-title">
              <button
                type="button"
                className="ed-title-use"
                title={`Add “${t.name}” to this video`}
                onClick={() => {
                  onUse(t)
                  setOpen(false)
                }}
              >
                <b>{t.name}</b>
                <small>{t.layer.text || ' '}</small>
              </button>
              <button
                type="button"
                className="ed-layer-del"
                aria-label={`Remove ${t.name} from saved titles`}
                title="Remove from saved titles"
                onClick={() => onForget(t.id)}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** A layer's "Save as a title": its name asked for in place, then kept in the catalog. */
function SaveTitle({ onSave }: { onSave: (name: string) => void }) {
  const [naming, setNaming] = useState<string | null>(null)
  if (naming === null) {
    return (
      <button type="button" className="ed-title-save" onClick={() => setNaming('')}>
        Save as a title
      </button>
    )
  }
  const done = () => {
    onSave(naming)
    setNaming(null)
  }
  return (
    <div className="ed-title-naming">
      <input
        autoFocus
        value={naming}
        placeholder="Name it — e.g. Drama title"
        aria-label="Name of the saved title"
        maxLength={60}
        onChange={(e) => setNaming(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') done()
          if (e.key === 'Escape') setNaming(null)
        }}
      />
      <button type="button" onClick={done}>
        Save
      </button>
      <button type="button" onClick={() => setNaming(null)}>
        Cancel
      </button>
      <small>Kept with its words, look and place, to add to your next videos in one press.</small>
    </div>
  )
}

export function TextLayers({
  layers,
  styles,
  typefaces,
  chosen,
  head,
  duration,
  onChoose,
  onAdd,
  onPatch,
  onRemove,
  titles,
  onSaveTitle,
  onUseTitle,
  onForgetTitle,
}: {
  layers: TextLayerIn[]
  styles: TextStyleOut[]
  typefaces: TypefaceOut[]
  chosen: string | null
  head: Playhead
  duration: number
  onChoose: (id: string, jump?: boolean) => void
  onAdd: () => void
  onPatch: (id: string, patch: Partial<TextLayerIn>) => void
  onRemove: (id: string) => void
  /** The channel's saved titles. */
  titles: SavedTitle[]
  onSaveTitle: (name: string, layer: TextLayerIn) => void
  onUseTitle: (t: SavedTitle) => void
  onForgetTitle: (id: string) => void
}) {
  //: As `BlurPanel`'s: its timing buttons follow the playhead while the panel is open.
  const at = usePlayhead(head)
  //: After the next paint, once for pointer and focus together — see the card below. No jump
  //: if either came from the timing row.
  const choosing = useRef(false)
  const jumping = useRef(true)
  const chooseSoon = (id: string, jump: boolean) => {
    jumping.current &&= jump
    if (choosing.current) return
    choosing.current = true
    requestAnimationFrame(() =>
      window.setTimeout(() => {
        choosing.current = false
        onChoose(id, jumping.current)
        jumping.current = true
      }, 0),
    )
  }

  return (
    <section className="ed-layers" aria-label="Text on the video">
      <header>
        <b>Text</b>
        <small>{layers.length ? `${layers.length} on the video` : 'Titles, labels, part numbers'}</small>
        <button type="button" onClick={onAdd}>
          + Add text
        </button>
      </header>
      <TitlePicker titles={titles} onUse={onUseTitle} onForget={onForgetTitle} />
      {layers.map((l, i) => (
        <div
          key={l.id}
          className="ed-layer"
          data-chosen={chosen === l.id}
          //: Chosen once the caret is down, not before it: choosing can move the preview,
          //: which redraws the editor, and the box waited for that to accept a key.
          onFocusCapture={(e) => chooseSoon(l.id, !onTiming(e))}
          onPointerDown={(e) => chooseSoon(l.id, !onTiming(e))}
        >
          {/*
           * As a blur card: its name with remove at the top right, then what it says, when it
           * shows, its size, and its look.
           */}
          <div className="ed-layer-tools">
            <b className="ed-blur-n">Text {i + 1}</b>
            <button
              type="button"
              className="ed-layer-del"
              title="Remove"
              onClick={() => onRemove(l.id)}
            >
              ×
            </button>
          </div>
          {/* A voice-over's words: what it says and when, both the piece's — only the look
              and the place are set here. */}
          {l.voiceover ? (
            <p className="ed-layer-said">
              <span>{l.text}</span>
              <small>
                Your voice-over’s words, shown while it is heard. Change them in Audio → Your voice.
              </small>
            </p>
          ) : (
            <LayerText
              text={l.text ?? ''}
              onText={(text) => onPatch(l.id, { text })}
            />
          )}
          <div className="ed-layer-time ed-time-tight" hidden={Boolean(l.voiceover)}>
            {/* The arrow is held to the end, so a range that breaks reads start, then "→ end". */}
            <span>
              {formatPosition(l.start_ms ?? 0, true)} →{' '}
              {l.end_ms == null ? 'end' : formatPosition(l.end_ms, true)}
            </span>
            <button
              type="button"
              disabled={l.end_ms != null && at >= l.end_ms}
              onClick={() => onPatch(l.id, { start_ms: Math.round(at) })}
            >
              Start here
            </button>
            <button
              type="button"
              disabled={at <= (l.start_ms ?? 0)}
              onClick={() => onPatch(l.id, { end_ms: Math.round(Math.min(at, duration)) })}
            >
              End here
            </button>
            <button
              type="button"
              disabled={(l.start_ms ?? 0) === 0 && l.end_ms == null}
              onClick={() => onPatch(l.id, { start_ms: 0, end_ms: null })}
            >
              Whole video
            </button>
          </div>
          <FormatBasics
            noun="text"
            sizeLabel="Text size"
            typefaces={typefaces}
            sizes={[SIZE_MIN, SIZE_MAX]}
            value={{
              size: l.size ?? 1,
              typeface: l.typeface ?? 'sans',
              bold: Boolean(l.bold),
              italic: Boolean(l.italic),
            }}
            onChange={(p) =>
              onPatch(l.id, {
                ...(p.size !== undefined ? { size: clampSize(p.size) } : {}),
                ...(p.typeface !== undefined ? { typeface: p.typeface } : {}),
                ...(p.bold !== undefined ? { bold: p.bold } : {}),
                ...(p.italic !== undefined ? { italic: p.italic } : {}),
              })
            }
          />
          <div className="ed-layer-tools">
            {/*
             * The look, chosen the way a caption's is: drawn in the style it selects — with
             * the renderer's own CSS for it, so what is shown is the look that burns in.
             */}
            <FormatPicker
              inline
              label="Text format"
              looks={styles.map((x) => ({
                id: x.id,
                name: x.name,
                style: { ...cssObject(x.css), fontSize: '13px', lineHeight: 1 },
                defaults: x.defaults,
              }))}
              value={{
                style: l.style ?? 'title',
                size: l.size ?? 1,
                typeface: l.typeface ?? 'sans',
                bold: Boolean(l.bold),
                italic: Boolean(l.italic),
                color: l.color ?? null,
                background: l.background ?? null,
                backgroundOpacity: l.background_opacity ?? null,
                shadow: l.shadow ?? null,
                shadowBlur: l.shadow_blur ?? null,
                stroke: l.stroke ?? null,
                strokeWidth: l.stroke_width ?? null,
                ring: l.ring ?? null,
                ringWidth: l.ring_width ?? null,
              }}
              onChange={(p) =>
                onPatch(l.id, {
                  ...(p.style !== undefined ? { style: p.style as TextLayerIn['style'] } : {}),
                  ...(p.size !== undefined
                    ? { size: clampSize(p.size) }
                    : {}),
                  ...(p.typeface !== undefined ? { typeface: p.typeface } : {}),
                  ...(p.bold !== undefined ? { bold: p.bold } : {}),
                  ...(p.italic !== undefined ? { italic: p.italic } : {}),
                  ...(p.background !== undefined ? { background: p.background } : {}),
                  ...(p.backgroundOpacity !== undefined
                    ? { background_opacity: p.backgroundOpacity }
                    : {}),
                  ...(p.shadow !== undefined ? { shadow: p.shadow } : {}),
                  ...(p.shadowBlur !== undefined ? { shadow_blur: p.shadowBlur } : {}),
                  ...(p.color !== undefined ? { color: p.color } : {}),
                  ...(p.stroke !== undefined ? { stroke: p.stroke } : {}),
                  ...(p.strokeWidth !== undefined ? { stroke_width: p.strokeWidth } : {}),
                  ...(p.ring !== undefined ? { ring: p.ring } : {}),
                  ...(p.ringWidth !== undefined ? { ring_width: p.ringWidth } : {}),
                })
              }
            />
          </div>
          <SaveTitle onSave={(name) => onSaveTitle(name, l)} />
        </div>
      ))}
    </section>
  )
}

/**
 * Background music under the dub, as its own panel beside Voice and Text: add a track, then
 * how loud it is and how it behaves. The file goes up like any other; once there it also gets
 * a row on the timeline under the voice.
 */
export function MusicPanel({
  music,
  problem,
  adding,
  voiced,
  onAdd,
  onChange,
  onPlace,
}: {
  music: DubMusic | null
  /** Why the music is not playing in the preview, when it is not. */
  problem: string | null
  adding: boolean
  /** A voice speaks over this video: only then is there anything for the music to dip under. */
  voiced: boolean
  onAdd: (file: File) => void
  onChange: (music: DubMusic | null) => void
  /** Where it sits on the timeline — through the editor's undo. */
  onPlace: (at: MusicPlacement) => void
}) {
  return (
    <section className="ed-layers ed-music" aria-label="Music">
      <header>
        <b>Music</b>
        {problem ? (
          <small role="alert" data-bad>
            {problem}
          </small>
        ) : (
          <small>{music ? music.name || 'Background music' : 'Plays under the voice'}</small>
        )}
        {music ? (
          <button type="button" onClick={() => onChange(null)}>
            Remove
          </button>
        ) : (
          <label className="ed-music-pick" data-busy={adding || undefined}>
            {adding ? 'Adding…' : '+ Add music'}
            <input
              type="file"
              accept="audio/*"
              hidden
              disabled={adding}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) onAdd(file)
                e.target.value = ''
              }}
            />
          </label>
        )}
      </header>
      {/* One to a row, as the voice's Speed and Volume are: beside the checkboxes, the slider
          was too short to set. */}
      {music ? (
        <div className="ed-dubmix">
          <SliderField
            label="Volume"
            name="Music volume"
            unit="%"
            value={Math.round((music.volume ?? 0.3) * 100)}
            min={0}
            max={100}
            barMin={0}
            barMax={100}
            step={5}
            ticks={[0, 25, 50, 75, 100]}
            onChange={(pct) => onChange({ ...music, volume: pct / 100 })}
          />
          <div className="ed-dubmix-voice ed-music-checks">
            {(
              [
                ...(voiced ? ([['duck', 'Lower while the voice speaks']] as const) : []),
                ['loop', 'Loop to the end of the video'],
                ['fade_out', 'Fade out at the end'],
              ] as const
            ).map(([key, text]) => (
              <label key={key} className="ed-dubmix-fade">
                <input
                  type="checkbox"
                  checked={music[key] !== false}
                  onChange={(e) => onChange({ ...music, [key]: e.target.checked })}
                />
                {text}
              </label>
            ))}
            {/* Moved or trimmed on the timeline: back to the whole video, from the top. */}
            {music.start_ms || music.in_ms || music.end_ms != null ? (
              <button
                type="button"
                className="ed-music-reset"
                onClick={() => onPlace({ start_ms: 0, in_ms: 0, end_ms: null })}
              >
                Play it from the start
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  )
}

/**
 * A slider to drag and a box to type an exact value — the voice's pace and its volume. The
 * bar covers `barMin`–`barMax`; the box takes anything in `min`–`max`, the server's own
 * range, and past the bar's end the knob waits there. Saved once the hand stops, as the video
 * volume is; the voice then re-places itself, speaking nothing again.
 */
export function SliderField({
  label,
  name,
  unit,
  value,
  min,
  max,
  barMin,
  barMax,
  step,
  ticks,
  onChange,
}: {
  label: string
  name: string
  unit: string
  value: number
  min: number
  max: number
  barMin: number
  barMax: number
  step: number
  ticks: number[]
  onChange: (v: number) => void
}) {
  const [draft, setDraft] = useState(value)
  const [typed, setTyped] = useState(String(value))
  useEffect(() => {
    setDraft(value)
    setTyped(String(value))
  }, [value])
  //: Held, not a dependency — the screen re-renders many times a second while playing.
  const save = useRef(onChange)
  save.current = onChange
  useEffect(() => {
    if (draft === value) return
    const t = setTimeout(() => save.current(draft), 400)
    return () => clearTimeout(t)
  }, [draft, value])

  const settle = (v: number) => {
    const clean = Math.round(Math.min(max, Math.max(min, v)) * 100) / 100
    setDraft(clean)
    setTyped(String(clean))
  }
  const ticksId = `ed-ticks-${name.replace(/\W+/g, '-').toLowerCase()}`
  return (
    <div className="ed-speed">
      <span>{label}</span>
      <div className="ed-speed-row">
        <input
          type="range"
          min={barMin}
          max={barMax}
          step={step}
          list={ticksId}
          value={Math.min(barMax, Math.max(barMin, draft))}
          aria-label={name}
          aria-valuetext={`${draft}${unit}`}
          onChange={(e) => settle(Number(e.target.value))}
        />
        <datalist id={ticksId}>
          {ticks.map((t) => (
            <option key={t} value={t} />
          ))}
        </datalist>
        <label className="ed-speed-box">
          <input
            type="number"
            min={min}
            max={max}
            step={step}
            value={typed}
            aria-label={`${name}, exactly`}
            onChange={(e) => setTyped(e.target.value)}
            onBlur={() => settle(typed.trim() === '' ? value : Number(typed))}
            onKeyDown={(e) => {
              if (e.key === 'Enter') settle(typed.trim() === '' ? value : Number(typed))
            }}
          />
          <i>{unit}</i>
        </label>
      </div>
    </div>
  )
}

/** The voice's pace, 0.5×–10× on the bar, 0.1×–10× typed — the server's own range. */
export function VoiceSpeed({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <SliderField
      label="Speed"
      name="Voice speed"
      unit="x"
      value={value}
      min={0.1}
      max={10}
      barMin={0.5}
      barMax={10}
      step={0.05}
      ticks={[0.5, 1, 2, 4, 6, 8, 10]}
      onChange={onChange}
    />
  )
}

/**
 * The narration's pictures, to put a different one under a line.
 *
 * A sheet rather than a dropdown on the row: the choice is visual, and thumbnails need room
 * to be judged. Closes on a pick, on Escape and on the backdrop.
 */
export function PicturePicker({
  line,
  current,
  pictures,
  onPick,
  onClose,
}: {
  line: number
  current: string | null
  pictures: { id: string; url: string; isClip: boolean }[]
  onPick: (id: string) => void
  onClose: () => void
}) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div
      className="pic-sheet"
      role="dialog"
      aria-modal="true"
      aria-label={`Picture for line ${line}`}
    >
      <button className="pic-scrim" aria-label="Close" onClick={onClose} />
      <div className="pic-card">
        <div className="pic-head">
          <b>Picture for line {line}</b>
          <button className="btn sm icon" onClick={onClose} aria-label="Close">
            <IconClose size={16} />
          </button>
        </div>
        <div className="pic-grid">
          {pictures.map((p) => (
            <button
              key={p.id}
              className={`pic-opt${p.url === current ? ' on' : ''}`}
              onClick={() => onPick(p.id)}
              aria-pressed={p.url === current}
            >
              {p.isClip ? (
                <video src={p.url} muted preload="metadata" playsInline />
              ) : (
                <img src={p.url} alt="" loading="lazy" />
              )}
              {p.url === current ? (
                <span className="pic-check">
                  <IconCheck size={14} />
                </span>
              ) : null}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

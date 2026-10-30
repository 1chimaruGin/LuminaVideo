/**
 * Identity kit.
 *
 * Set once, inherited by everything after. The voice leads because the brief calls it the
 * strongest retention hook; the rest is cheap to change and sits below it.
 */
import { useEffect, useRef, useState } from 'react'

import { assetUrl } from '../../api/client'
import { useFonts, useLanguages, useTextStyles } from '../../api/queries'
import markUrl from '../../assets/lumina-disc-320.webp'
import type { Studio } from '../live'
import { View } from '../Shell'
import { IconCheck, IconMic, IconPlay, IconRefresh, IconUpload } from '../icons'

/**
 * Whose mark goes on the finished video.
 *
 * Ours by default, because a video that leaves here unbranded is a video nobody can trace
 * back. The other two are the same question answered differently — "whose mark, if any" — so
 * they are one control rather than a toggle and a picker.
 */
const MARKS: { id: 'lumina' | 'own' | 'none'; name: string; note: string }[] = [
  { id: 'lumina', name: 'Lumina', note: 'Our mark, bottom right' },
  { id: 'own', name: 'Your logo', note: 'Upload a PNG with transparency' },
  { id: 'none', name: 'None', note: 'Nothing burnt in' },
]

/** The spoken word's colour: the board's five, the same gold-first order. */
const HIGHLIGHTS = ['#f2b65a', '#6e8bff', '#5fd3a0', '#ff7a9c', '#f4f5f8']

export function Identity({ s }: { s: Studio }) {
  const languages = useLanguages()
  //: The presets from the renderer, the same list the editor offers captions and text.
  const styles = useTextStyles()
  const fonts = useFonts()
  const logo = useRef<HTMLInputElement>(null)
  const caption = styles.data?.find((c) => c.id === s.captionStyle) ?? styles.data?.[0]
  const highlight = s.captionHighlight?.toLowerCase() ?? null

  return (
    <View>
      <div className="idk">
        <section className="idk-main">
          <div className="idk-head">
            <h1>Identity kit</h1>
            <p>
              Set this once. Every new video starts with it, so your channel always looks and
              sounds like you.
            </p>
          </div>

          <div className={`card idk-voice${s.voiceReady ? ' ready' : ''}`}>
            <span className="idk-voice-icon">
              <IconMic size={17} />
            </span>
            <span className="idk-voice-text">
              <b>Your voice</b>
              <span>
                {s.voiceReady
                  ? 'Used in every video you make'
                  : 'Not recorded yet · a minute of reading, once'}
              </span>
            </span>
            {/* Honest about whether a voice has actually been recorded: the line above says
                "not recorded yet" until one exists, and "Ready" is shown only once it does. */}
            {s.voiceReady ? (
              <span className="tag good">
                <IconCheck size={13} />
                Ready
              </span>
            ) : null}
            <span className="idk-voice-actions">
              {s.voiceReady ? (
                <>
                  <button className="btn sm" disabled title="Playback is not connected yet">
                    <IconPlay size={15} />
                    Hear it
                  </button>
                  <button className="btn sm" onClick={() => s.go('voice')}>
                    <IconRefresh size={15} />
                    Re-record
                  </button>
                </>
              ) : (
                <button className="btn sm" onClick={() => s.go('voice')}>
                  Record
                </button>
              )}
            </span>
          </div>

          <div className="idk-block">
            <h2>Captions</h2>
            {/* The sample alone, as the board draws it; the name is what the tile is called
                to a screen reader and on hover. */}
            <div className="idk-presets">
              {(styles.data ?? []).map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className="card idk-preset"
                  aria-pressed={s.captionStyle === c.id}
                  aria-label={c.name}
                  onClick={() => s.setCaptionStyle(c.id)}
                  title={c.name}
                >
                  <span style={cssToObject(c.css)}>Aa</span>
                </button>
              ))}
              {styles.isLoading ? <p className="idk-muted">Loading the styles…</p> : null}
            </div>
            <div className="idk-tune">
              <span className="idk-tune-part" role="group" aria-label="Highlight">
                <span className="idk-label">Highlight</span>
                {HIGHLIGHTS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className="idk-swatch"
                    style={{ background: c }}
                    aria-pressed={highlight === c}
                    aria-label={c}
                    title={
                      highlight === c
                        ? 'The style’s own colour again'
                        : 'The colour of the word being spoken'
                    }
                    //: Pressing the chosen one again hands the colour back to the style.
                    onClick={() => s.setCaptionFormat({ highlight: highlight === c ? null : c })}
                  />
                ))}
              </span>
              <label className="idk-tune-part">
                <span className="idk-label">Typeface</span>
                <select
                  className="idk-select idk-face"
                  value={s.captionTypeface}
                  onChange={(e) => s.setCaptionTypeface(e.target.value)}
                >
                  {(fonts.data?.typefaces ?? [{ id: s.captionTypeface, name: 'Sans' }]).map(
                    (f) => (
                      <option key={f.id} value={f.id}>
                        {f.name}
                      </option>
                    ),
                  )}
                </select>
              </label>
            </div>
          </div>

          <div className="idk-block">
            <h2>Watermark</h2>
            {/*
             * The watermark, which is a real setting rather than a line of copy.
             *
             * It sits above the rest of the look because it is the only part of it that
             * changes what leaves the product.
             */}
            <div className="idk-mark">
              <span className="idk-seg" role="group" aria-label="Watermark">
                {MARKS.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    aria-pressed={s.watermark === m.id}
                    title={m.note}
                    onClick={() => {
                      //: Choosing "your logo" with nothing uploaded opens the picker instead
                      //: of selecting an option that would silently fall back to ours.
                      if (m.id === 'own' && !s.logoAssetId) logo.current?.click()
                      else s.setWatermark(m.id)
                    }}
                  >
                    {m.name}
                  </button>
                ))}
              </span>
              {s.watermark === 'own' ? (
                <span className="idk-logo">
                  {s.logoAssetId ? (
                    <img className="mark-swatch" src={assetUrl(s.logoAssetId)} alt="Your logo" />
                  ) : null}
                  <button className="btn sm" onClick={() => logo.current?.click()}>
                    <IconUpload size={15} />
                    {s.logoAssetId ? 'Replace logo' : 'Upload your logo'}
                  </button>
                </span>
              ) : null}
            </div>
            {/* The server keeps the mark on until an account has bought credits; the control
                still records the preference so nothing is lost when that day comes. */}
            {s.watermark !== 'lumina' ? (
              <p className="idk-muted">
                Kept for later: during the beta every export carries the Lumina mark.
              </p>
            ) : null}

            <input
              ref={logo}
              type="file"
              accept="image/png,image/svg+xml,image/webp"
              hidden
              onChange={(e) => {
                const file = e.target.files?.[0]
                //: Cleared so choosing the same file twice still fires a change event.
                e.target.value = ''
                //: Never rejects: a failed upload is said in a toast by `setLogo` itself.
                if (file) void s.setLogo(file)
              }}
            />
          </div>

          <div className="idk-fields">
            <label className="idk-field">
              <span className="idk-label">Your channel speaks</span>
              {/*
               * From the server, not from a list in the app. This offered Japanese, Korean,
               * Chinese, Vietnamese and Tagalog — none of which had a language pack, so
               * choosing any of them made every project fail with a 400 the picker itself had
               * invited. A language is available exactly when something can render it.
               */}
              <select
                className="idk-select"
                value={s.language}
                onChange={(e) => s.setLanguage(e.target.value)}
              >
                {(languages.data ?? [{ code: s.language, name: s.language, english: '' }]).map(
                  (l) => (
                    <option key={l.code} value={l.code}>
                      {l.english && l.english !== l.name ? `${l.name} · ${l.english}` : l.name}
                    </option>
                  ),
                )}
              </select>
            </label>
            <Names terms={s.glossary} onSave={s.setGlossary} />
          </div>
          {languages.data && !languages.data.some((l) => l.can_listen) ? (
            <p className="idk-muted">
              This server cannot read speech from a video yet. Subtitle and Clip still work —
              attach the video&rsquo;s .srt or its script and they will use that.
            </p>
          ) : null}
        </section>

        {/*
         * The kit, applied. Drawn from the same choices the controls hold — the caption
         * preset's own CSS and the chosen mark — so it can only show what a video would get.
         */}
        <aside className="idk-preview" aria-label="Preview">
          <div className="idk-still">
            {caption ? (
              <span className="idk-still-caption">
                <span style={cssToObject(caption.css)}>Light is fast</span>
              </span>
            ) : null}
            {s.watermark === 'lumina' || (s.watermark === 'own' && !s.logoAssetId) ? (
              <span className="idk-still-mark">
                <img src={markUrl} alt="" />
                Lumina
              </span>
            ) : s.watermark === 'own' && s.logoAssetId ? (
              <span className="idk-still-mark">
                <img className="own" src={assetUrl(s.logoAssetId)} alt="" />
              </span>
            ) : null}
          </div>
          <span className="idk-muted">How your next video starts</span>
        </aside>
      </div>
    </View>
  )
}

/**
 * The words every translation keeps exactly as written, as one comma-separated line.
 *
 * The same list the editor adds to when a word is kept there. Saved when the box is left, not
 * on each key: a half-typed name saved mid-word would go into the next translation as it was.
 */
function Names({ terms, onSave }: { terms: string[]; onSave: (terms: string[]) => void }) {
  const joined = terms.join(', ')
  const [draft, setDraft] = useState(joined)
  //: A save that comes back, or a word kept in the editor, shows here when not mid-edit.
  const editing = useRef(false)
  useEffect(() => {
    if (!editing.current) setDraft(joined)
  }, [joined])

  const save = () => {
    editing.current = false
    const next = draft
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean)
    if (next.join(', ') !== joined) onSave(next)
  }

  return (
    <label className="idk-field">
      <span className="idk-label">Names to always spell your way</span>
      <input
        className="idk-select idk-input"
        value={draft}
        placeholder="Names, places, brands — separated by commas"
        onFocus={() => (editing.current = true)}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
        }}
      />
    </label>
  )
}

/** Caption samples carry literal CSS so they preview as the real caption styles. */
function cssToObject(css: string): Record<string, string> {
  return Object.fromEntries(
    css
      .split(';')
      .map((d) => d.split(/:(.+)/))
      .filter((p) => p.length > 1)
      .map(([k, v]) => [
        k!.trim().replace(/-([a-z])/g, (_, c: string) => c.toUpperCase()),
        v!.trim(),
      ]),
  )
}

/**
 * Identity kit.
 *
 * Set once, inherited by everything after. The voice leads because the brief calls it the
 * strongest retention hook; the rest is cheap to change and sits below it.
 */
import { useRef } from 'react'

import { assetUrl } from '../../api/client'
import { useLanguages, useTextStyles } from '../../api/queries'
import markUrl from '../../assets/lumina-disc.png'
import type { Studio } from '../live'
import { View } from '../Shell'
import { IconCheck, IconMic, IconPlay, IconRefresh, IconUpload } from '../icons'

const LOOK: [string, string][] = [
  ['Type', 'Space Grotesk · IBM Plex Sans'],
  ['Intro / outro', '2s sting · subscribe card'],
]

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
const SWATCHES = ['#f2f5ff', '#5b8cff', '#9a7bff', '#ffc36b']

export function Identity({ s }: { s: Studio }) {
  const languages = useLanguages()
  //: The presets from the renderer, the same list the editor offers captions and text.
  const styles = useTextStyles()
  const logo = useRef<HTMLInputElement>(null)
  const caption = styles.data?.find((c) => c.id === s.captionStyle) ?? styles.data?.[0]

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
              <IconMic size={18} />
            </span>
            <span className="idk-voice-text">
              <b>Your voice</b>
              <span>
                {s.voiceReady
                  ? 'Used in every video you make'
                  : 'Not recorded yet · a minute of reading, once'}
              </span>
            </span>
            {/* Honest about whether a voice has actually been recorded. Claiming "Ready"
                before one exists makes the first video that uses it a surprise. */}
            {s.voiceReady ? (
              <span className="tag good">
                <IconCheck size={13} />
                Ready
              </span>
            ) : (
              <span className="tag">Not recorded</span>
            )}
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
                  <IconMic size={15} />
                  Record it now
                </button>
              )}
            </span>
          </div>

          <div className="idk-block">
            <h2>Captions</h2>
            <div className="idk-presets">
              {(styles.data ?? []).map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className="card idk-preset"
                  aria-pressed={s.captionStyle === c.id}
                  onClick={() => s.setCaptionStyle(c.id)}
                  title={c.name}
                >
                  <span className="idk-preset-sample">
                    <span style={cssToObject(c.css)}>Aa</span>
                  </span>
                  <em>{c.name}</em>
                </button>
              ))}
              {styles.isLoading ? <p className="idk-muted">Loading the styles…</p> : null}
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

          <div className="idk-block">
            <h2>Your channel speaks</h2>
            {/*
             * From the server, not from a list in the app. This offered Japanese, Korean,
             * Chinese, Vietnamese and Tagalog — none of which have a language pack, so choosing
             * any of them made every project fail with a 400 the picker itself had invited.
             * A language is available exactly when something can render it.
             */}
            <div className="chips">
              {(languages.data ?? []).map((l) => (
                <button
                  key={l.code}
                  className="chip"
                  aria-pressed={s.language === l.code}
                  onClick={() => s.setLanguage(l.code)}
                  title={l.english}
                >
                  {l.name}
                </button>
              ))}
            </div>
            {languages.data && !languages.data.some((l) => l.can_listen) ? (
              <p className="idk-muted">
                This server cannot read speech from a video yet. Subtitle and Clip still work —
                attach the video&rsquo;s .srt or its script and they will use that.
              </p>
            ) : null}
          </div>

          <div className="card idk-series">
            <span>
              <b>Series memory</b>
              <span>Keep the next video looking like this one</span>
            </span>
            <button
              type="button"
              role="switch"
              className="idk-switch"
              aria-checked={s.seriesMemory}
              aria-label="Series memory"
              onClick={() => s.setSeriesMemory(!s.seriesMemory)}
            >
              <i />
            </button>
          </div>

          <div className="idk-block">
            <h2>Look</h2>
            <div className="card idk-look">
              <div className="idk-look-row">
                <span>Palette</span>
                <span className="idk-swatches">
                  {SWATCHES.map((c) => (
                    <i key={c} style={{ background: c }} />
                  ))}
                </span>
              </div>
              {LOOK.map(([k, v]) => (
                <div className="idk-look-row" key={k}>
                  <span>{k}</span>
                  <span className="idk-muted">{v}</span>
                </div>
              ))}
            </div>
          </div>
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

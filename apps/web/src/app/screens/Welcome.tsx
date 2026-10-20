/**
 * Welcome — the first minute of a new account.
 *
 * Three short questions instead of a tour: what you make, what your channel is called and
 * which languages you work in, and what the free credits buy. Shown once, to an account with no
 * videos that has not been welcomed yet; skipping is as good as finishing. The answers land on
 * the channel — its name and language are what every later video inherits — so nothing asked
 * here is asked again.
 */
import { useState } from 'react'

import { useChannel, useEditChannel, useLanguages, useSession } from '../../api/queries'
import type { Studio } from '../live'
import { HeaderAction, View } from '../Shell'

const MAKES = [
  ['food', 'Food and travel', 'Places, dishes, trips'],
  ['recaps', 'Drama and film recaps', 'Stories, episodes, movies'],
  ['explain', 'Explainers', 'How things work, facts'],
  ['vlog', 'Vlogs', 'My day, my life'],
  ['business', 'Business', 'Products, shop, ads'],
  ['news', 'News', 'What happened today'],
] as const

export function Welcome({ s, onDone }: { s: Studio; onDone: () => void }) {
  const channel = useChannel()
  const session = useSession()
  const langs = useLanguages()
  const edit = useEditChannel({ inline: true })
  const [step, setStep] = useState(1)
  const [makes, setMakes] = useState<ReadonlySet<string>>(() => new Set())
  const [name, setName] = useState('')
  const [language, setLanguage] = useState('')

  const shownName = name || channel.data?.name || ''
  //: Greeted as Home greets them: a first name if they gave one, then the channel's.
  const who = session.data?.display_name?.trim().split(/\s+/)[0] || channel.data?.name?.trim() || ''
  const shownLanguage = language || channel.data?.language || s.language || 'en'
  const finish = (go: () => void) => {
    edit.mutate(
      {
        ...(shownName.trim() ? { name: shownName.trim() } : {}),
        language: shownLanguage,
        identity: { welcomed: true, makes: [...makes] },
      },
      { onSettled: () => (onDone(), go()) },
    )
  }
  const skip = () => {
    edit.mutate({ identity: { welcomed: true } }, { onSettled: onDone })
  }

  return (
    // Not the reading measure: the design's three choices across want a little more than it.
    <View center>
      {/* Top right, as drawn: the welcome owns the header while it is on screen. */}
      <HeaderAction>
        <button type="button" className="btn quiet sm wl-skip" onClick={skip}>
          Skip for now
        </button>
      </HeaderAction>
      <div className="wl">
        <div className="wl-dots" aria-label={`Step ${step} of 3`}>
          {[1, 2, 3].map((i) => (
            <i key={i} data-on={i <= step || undefined} />
          ))}
        </div>

        {step === 1 ? (
          <section className="wl-step" aria-label="What you make">
            <div className="wl-head">
              <h1 className="big">{who ? `Welcome, ${who}.` : 'Welcome.'} What do you make?</h1>
              <p className="lede">So Lumina can start you in the right place. Pick any that fit.</p>
            </div>
            <div className="wl-grid">
              {MAKES.map(([id, title, line]) => (
                <button
                  key={id}
                  type="button"
                  className="tile"
                  aria-pressed={makes.has(id)}
                  onClick={() =>
                    setMakes((was) => {
                      const next = new Set(was)
                      if (next.has(id)) next.delete(id)
                      else next.add(id)
                      return next
                    })
                  }
                >
                  <b>{title}</b>
                  <small>{line}</small>
                </button>
              ))}
            </div>
          </section>
        ) : step === 2 ? (
          <section className="wl-step" aria-label="Your channel">
            <div className="wl-head">
              <h1 className="big">Your channel</h1>
              <p className="lede">
                Every video you make here belongs to it — same voice, same captions, same look.
              </p>
            </div>
            <label className="field">
              <span>Channel name</span>
              <input value={shownName} maxLength={120} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="field">
              <span>You mostly speak</span>
              <select value={shownLanguage} onChange={(e) => setLanguage(e.target.value)}>
                {(langs.data ?? []).map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
          </section>
        ) : (
          <section className="wl-step" aria-label="Your credits">
            <div className="wl-head">
              <h1 className="big">
                You have <em className="wl-gold">{s.balanceKnown ? s.balance : 500}</em> credits
              </h1>
              <p className="lede">
                Enough to dub about twenty minutes in a Premium voice. A good first one:
              </p>
            </div>
            <button type="button" className="card wl-first" onClick={() => finish(() => s.go('start'))}>
              <span className="wl-first-art" aria-hidden="true" />
              <span className="wl-first-t">
                <b>Dub one of your videos</b>
                <small>Drop in a video you already posted. It takes a few minutes.</small>
              </span>
              <span className="btn primary">Start</span>
            </button>
            <div className="wl-two">
              <button type="button" className="tile" onClick={() => finish(() => s.go('voice'))}>
                <b>Set up your voice</b>
                <small>One minute · free</small>
              </button>
              <button type="button" className="tile" onClick={() => finish(() => s.go('identity'))}>
                <b>Pick your caption style</b>
                <small>Used on every video</small>
              </button>
            </div>
          </section>
        )}

        <div className="wl-nav">
          {step > 1 ? (
            <button type="button" className="btn quiet" onClick={() => setStep(step - 1)}>
              Back
            </button>
          ) : (
            <span />
          )}
          {step < 3 ? (
            <button type="button" className="btn primary" onClick={() => setStep(step + 1)}>
              Continue
            </button>
          ) : (
            <button type="button" className="btn primary" onClick={() => finish(() => s.go('home'))}>
              Go to the studio
            </button>
          )}
        </div>
      </div>
    </View>
  )
}

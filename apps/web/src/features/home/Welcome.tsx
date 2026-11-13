/**
 * Welcome — the first minute of a new account, in the new frame.
 *
 * Three short questions instead of a tour: what you make, what your channel is called and
 * which language you speak, and what the free credits buy. Shown once, to an account with no
 * videos that has not been welcomed; skipping counts as finishing. The answers land on the
 * channel, so nothing asked here is asked again.
 */
import { useState } from 'react'

import { useChannel, useEditChannel, useLanguages, useSession } from '../../api/queries'
import type { Studio } from '../../app/live'
import { Select } from '../../ui/Select'
import { IconDub, IconMic, IconSubtitle } from '../../ui/icons'
import { languageGroups } from '../voice/voices'
import { startTask } from './tasks'
import './welcome.css'

const MAKES = [
  ['food', 'Food and travel', 'Places, dishes, trips'],
  ['recaps', 'Drama and film recaps', 'Stories, episodes, movies'],
  ['explain', 'Explainers', 'How things work, facts'],
  ['vlog', 'Vlogs', 'My day, my life'],
  ['business', 'Business', 'Products, shop, ads'],
  ['news', 'News', 'What happened today'],
] as const

export function Welcome({ s }: { s: Studio }) {
  const channel = useChannel()
  const session = useSession()
  const langs = useLanguages()
  const edit = useEditChannel({ inline: true })
  const [step, setStep] = useState(1)
  const [makes, setMakes] = useState<ReadonlySet<string>>(() => new Set())
  const [name, setName] = useState<string | null>(null)
  const [language, setLanguage] = useState('')

  const shownName = name ?? channel.data?.name ?? ''
  const who = session.data?.display_name?.trim().split(/\s+/)[0] || channel.data?.name?.trim() || ''
  const shownLanguage = language || channel.data?.language || s.language || 'en'
  const finish = (go: () => void) =>
    edit.mutate(
      {
        ...(shownName.trim() ? { name: shownName.trim() } : {}),
        language: shownLanguage,
        identity: { welcomed: true, makes: [...makes] },
      },
      { onSettled: go },
    )
  const skip = () => edit.mutate({ identity: { welcomed: true } })

  return (
    <div className="wc">
      <div className="wc-top">
        <div className="wc-dots" aria-label={`Step ${step} of 3`}>
          {[1, 2, 3].map((i) => (
            <i key={i} data-on={i <= step || undefined} />
          ))}
        </div>
        <button type="button" className="ui-chip" onClick={skip} disabled={edit.isPending}>
          Skip for now
        </button>
      </div>

      {step === 1 ? (
        <section className="wc-step" aria-label="What you make">
          <span className="wc-eyebrow">Welcome</span>
          <h1>{who ? `Hello, ${who}. What do you make?` : 'What do you make?'}</h1>
          <p>So Lumina can start you in the right place. Pick any that fit.</p>
          <div className="wc-grid">
            {MAKES.map(([id, title, line]) => (
              <button
                key={id}
                type="button"
                className="wc-tile"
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
        <section className="wc-step" aria-label="Your channel">
          <span className="wc-eyebrow">Your channel</span>
          <h1>Every video here belongs to it</h1>
          <p>Same voice, same captions, same look — set once, used by every video after.</p>
          <div className="wc-fields">
            <label className="wc-f">
              <span>Channel name</span>
              <input
                className="wc-well"
                value={shownName}
                maxLength={120}
                placeholder="My channel"
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <div className="wc-f">
              <span>You mostly speak</span>
              <Select
                className="wc-selbtn"
                label="You mostly speak"
                value={shownLanguage}
                groups={languageGroups(langs.data ?? [])}
                onChange={setLanguage}
              />
            </div>
          </div>
        </section>
      ) : (
        <section className="wc-step" aria-label="Your credits">
          <span className="wc-eyebrow">Your credits</span>
          <h1>
            You have <em>{s.balanceKnown ? s.balance.toLocaleString() : '—'}</em> credits
          </h1>
          <p>Every tool shows its cost before it starts. A good first one:</p>
          <div className="wc-firsts">
            <button
              type="button"
              className="wc-first"
              onClick={() => finish(() => startTask(s, 'dub'))}
            >
              <span className="wc-ico">
                <IconDub />
              </span>
              <span>
                <b>Dub one of your videos</b>
                <small>Drop in a video you already posted. It takes a few minutes.</small>
              </span>
            </button>
            <button
              type="button"
              className="wc-first"
              onClick={() => finish(() => startTask(s, 'subtitle_only'))}
            >
              <span className="wc-ico">
                <IconSubtitle />
              </span>
              <span>
                <b>Subtitle a video</b>
                <small>Captions in any language, checked by you.</small>
              </span>
            </button>
            <button type="button" className="wc-first" onClick={() => finish(() => s.go('voice'))}>
              <span className="wc-ico">
                <IconMic />
              </span>
              <span>
                <b>Set up your voice</b>
                <small>Read aloud for a minute, once.</small>
              </span>
            </button>
          </div>
        </section>
      )}

      <div className="wc-nav">
        {step > 1 ? (
          <button type="button" className="ui-chip" onClick={() => setStep(step - 1)}>
            Back
          </button>
        ) : (
          <span />
        )}
        {step < 3 ? (
          <button type="button" className="ui-go" onClick={() => setStep(step + 1)}>
            Continue
          </button>
        ) : (
          <button
            type="button"
            className="ui-go"
            disabled={edit.isPending}
            onClick={() => finish(() => s.go('home'))}
          >
            Go to the studio
          </button>
        )}
      </div>
    </div>
  )
}

/**
 * Made with Lumina → "Make one like this" (`research/ui/examples3` design C, picked 9 Nov 2026):
 * a quick box over Home. The example's poster, one box for the creator's topic, what is kept from
 * it as pills, and the first step. "Change…" opens the full page with the same settings (design
 * A: the Explainer with a "Like Noodles" chip, The Long Con's own page, or Story in its genre
 * and look).
 */
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { messageOf, shortfallOf } from '../../api/errors'
import { useAngles, useSeriesPrices, useStartEpisode } from '../../api/queries'
import { IconClose } from '../../ui/icons'
import { bareName } from '../voice/voices'
import { ANGLES_SOON } from '../series/angles'
import { languageName, useTold } from '../series/told'
import { nameOfLook } from '../series/who'
import type { Example } from './examples'

/** Every example is about a minute, told in stills. */
const SECONDS = 60

/** The button under an example: opens the quick box, or says nothing while its format is coming. */
export function MakeLike({ example, className }: { example: Example; className: string }) {
  const [open, setOpen] = useState(false)
  if (!example.make) return null
  return (
    <>
      <button type="button" className={className} onClick={() => setOpen(true)}>
        Make one like this
      </button>
      {open ? <LikeSheet example={example} onClose={() => setOpen(false)} /> : null}
    </>
  )
}

function LikeSheet({ example, onClose }: { example: Example; onClose: () => void }) {
  const make = example.make!
  const angles = useAngles()
  const prices = useSeriesPrices()
  const begin = useStartEpisode()
  const t = useTold({})
  const [topic, setTopic] = useState('')
  const box = useRef<HTMLInputElement>(null)
  useEffect(() => {
    box.current?.focus()
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onClose])

  const conned = make.format === 'long_con'
  const story = make.format === 'story' ? make : null
  const angleId = make.format === 'explainer' ? make.angle : null
  const angle = angleId
    ? (angles.data?.find((a) => a.id === angleId)?.name ??
        ANGLES_SOON.find(([id]) => id === angleId)?.[1]) ||
      null
    : null
  const ideas =
    make.format === 'explainer' ? (angles.data?.find((a) => a.id === make.angle)?.ideas ?? []) : []
  const voice = t.voices.find((v) => v.id === t.told.voice)
  const named = voice ? voice.name || bareName(voice.id) : null
  const voiceName = named ? named.charAt(0).toUpperCase() + named.slice(1) : null
  const said = `${languageName(t.told.language)}${t.told.subtitles ? `, ${languageName(t.told.subtitles)} subs` : ''}`
  const kept =
    make.format === 'long_con'
      ? ['The Long Con', voiceName, said]
      : make.format === 'story'
        ? [`Story · ${make.genre}`, nameOfLook(make.look), voiceName, said, `${SECONDS} s`]
        : [
            angle,
            nameOfLook(make.look),
            make.host ? 'A stick-figure you' : null,
            voiceName,
            said,
            `${SECONDS} s`,
          ]
  const p = prices.data
  //: A Story starts at its script; an Explainer at its facts.
  const first = p ? (story ? p.write : p.research) : null
  const total = p && !conned ? (story ? 0 : p.research) + p.write + p.board + p.finish : null
  const missing =
    topic.trim().length < 3
      ? story
        ? 'Say what happens'
        : 'Type your topic'
      : !t.told.voice
        ? 'Pick a voice under Change…'
        : null
  const words = encodeURIComponent(topic.trim())
  const about = words ? `&topic=${words}` : ''
  const change = conned
    ? `#/create?new=own&format=long_con${about}`
    : story
      ? `#/create?story=new&kind=${story.kind}&look=${story.look}${about}`
      : `#/create?explainer=new&ex=${example.id}${about}`

  const told = { language: t.told.language, voice: t.told.voice ?? '', subtitles: t.told.subtitles }
  const go = () => {
    if (missing || begin.isPending) return
    begin.mutate(
      make.format === 'long_con'
        ? { format: 'long_con', topic: topic.trim(), show_id: null, ...told }
        : make.format === 'story'
          ? {
              format: 'story',
              topic: topic.trim(),
              script: '',
              kind: make.kind,
              joke: '',
              characters: [],
              narrator: true,
              look: make.look,
              seconds: SECONDS,
              motion: 'stills',
              own_voices: false,
              show_id: null,
              ...told,
            }
          : {
              format: 'explainer',
              topic: topic.trim(),
              show_id: null,
              angle: make.angle,
              look: make.look,
              host: Boolean(make.host),
              character: { kind: 'stick' },
              titles: true,
              detail: false,
              motion: 'stills',
              seconds: SECONDS,
              ...told,
            },
      {
        onSuccess: (made) => {
          window.location.hash = `#/create?e=${made.id}`
        },
      },
    )
  }
  const short = shortfallOf(begin.error)

  //: On the body, in the Studio's colours: a fixed box inside an animated page would be held
  //: to the page instead of the window.
  return createPortal(
    <div className="lv">
      <div className="hm-sheet-veil" onClick={onClose}>
        <form
          className="hm-sheet"
          role="dialog"
          aria-modal="true"
          aria-label={`Make one like ${example.title}`}
          onClick={(e) => e.stopPropagation()}
          onSubmit={(e) => {
            e.preventDefault()
            go()
          }}
        >
          <div className="hm-sheet-head">
            <img src={`/examples/${example.id}.webp`} alt="" />
            <span>
              <b>Make one like {example.title}</b>
              <small>Your topic, told the same way</small>
            </span>
            <button type="button" className="hm-sheet-x" aria-label="Close" onClick={onClose}>
              <IconClose />
            </button>
          </div>
          <input
            ref={box}
            className="hm-sheet-in"
            value={topic}
            maxLength={200}
            placeholder={ideas[0] ?? 'Your topic'}
            aria-label="Your topic"
            onChange={(e) => setTopic(e.target.value)}
          />
          <div className="hm-sheet-uses" aria-label="Kept from it">
            {kept.filter(Boolean).map((x) => (
              <span key={x}>{x}</span>
            ))}
            <a href={change}>Change…</a>
          </div>
          {begin.error ? (
            <p className="tk-problem" role="alert">
              {short
                ? `This needs ${short.needed} credits and you have ${short.available}.`
                : messageOf(begin.error)}
            </p>
          ) : null}
          <div className="hm-sheet-end">
            <span className="hm-sheet-cost">
              {missing ??
                (p
                  ? `${story ? 'Script' : 'Facts'} ${first} now · ${total !== null ? `about ${total} in all` : 'each step after says its price'}`
                  : '')}
            </span>
            <button
              type="submit"
              className="ui-go"
              disabled={Boolean(missing) || begin.isPending}
              title={missing ?? undefined}
            >
              {begin.isPending ? 'Starting…' : story ? 'Write the story' : 'Find the facts'}
              {p ? <em>{first}</em> : null}
            </button>
          </div>
        </form>
      </div>
    </div>,
    document.body,
  )
}

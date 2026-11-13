/**
 * A task's first step: what it needs, asked for in its own words — "The video to dub", not "Paste a link, write an
 * idea, or drop a file" — with what it will cost beside the button, and how the task works beside the form.
 *
 * The whole card takes a dropped file: aiming a drag at a box is the hard part of dragging. On Narrate a drop adds to
 * the pictures, in the order dropped, because the order is the edit.
 */
import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react'

import type { LanguageOut } from '@lumina/client'

import { useLanguages, useProjects, useTariff } from '../../api/queries'
import { speakMs } from '../../app/data'
import type { Studio } from '../../app/live'
import { type Choice, type ChoiceGroup, Select } from '../../ui/Select'
import { formatLength } from '../../app/time'
import { IconClose, IconFilm, IconUpload } from '../../ui/icons'
import {
  ACCEPTS,
  accepts,
  AUTO,
  COPY,
  estimate,
  isSubtitleFile,
  type Lane,
  type Look,
  LOOKS,
  priceLine,
  scripted,
  scriptLines,
  sizeOf,
  type Teller,
  TELLERS,
} from './lanes'

/** A video already uploaded, picked instead of a new one. */
export type Reused = { assetId: string; title: string; length: string }

/** Everything the form has been given — kept by the page, so a failed send comes back to it as it was. */
export type Draft = {
  file: File | null
  shots: File[]
  words: File | null
  reused: Reused | null
  /** The name on a video task, the script on Narrate. */
  text: string
  spoken: string
  into: string
  narrator: Teller
  look: Look
}

export function newDraft(s: Studio, lane: Lane): Draft {
  //: A file dropped on Home's start bar arrives here: as the video, or on Narrate as the first picture.
  const seeded = s.seed?.file ?? null
  const asShot = Boolean(seeded && scripted(lane) && accepts(seeded, ACCEPTS[lane]))
  return {
    file: !asShot && seeded && accepts(seeded, ACCEPTS[lane]) ? seeded : null,
    shots: asShot && seeded ? [seeded] : [],
    words: null,
    //: An episode from the Split screen arrives already uploaded.
    reused: s.seed?.reused ?? null,
    text: s.seed?.text ?? '',
    spoken: AUTO,
    into: s.language,
    narrator: 'third',
    look: 'frames',
  }
}

export function Form({
  s,
  lane,
  draft,
  set,
  sending,
  failed,
  onSend,
}: {
  s: Studio
  lane: Lane
  draft: Draft
  set: (change: Partial<Draft>) => void
  sending: boolean
  /** Why the last send did not work, in the server's words. */
  failed: string | null
  onSend: (length: number | null, credits: string) => void
}) {
  const copy = COPY[lane]
  const langs = useLanguages()
  const tariff = useTariff()
  const projects = useProjects()
  const picker = useRef<HTMLInputElement>(null)
  const wordPicker = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [nudge, setNudge] = useState<string | null>(null)
  const [badFile, setBadFile] = useState<string | null>(null)
  const [browsing, setBrowsing] = useState(false)
  const script = scripted(lane)
  const fromVideo = !script
  const { file, shots, words, reused, text } = draft
  const length = useFileLength(file)

  //: The videos already uploaded, each once: the same file subtitled twice is two projects and one video.
  const mine = useMemo<Reused[]>(() => {
    const seen = new Set<string>()
    const out: Reused[] = []
    for (const p of projects.data ?? []) {
      const id = p.source_asset_id
      if (!id || seen.has(id)) continue
      seen.add(id)
      out.push({
        assetId: id,
        title: p.title || 'Untitled',
        length: p.source_duration_ms ? formatLength(p.source_duration_ms) : 'video',
      })
    }
    return out
  }, [projects.data])

  //: No speech engine on this server: the words have to come from a file, and that is known before anything uploads.
  const deaf = langs.data?.every((l) => !l.can_listen) ?? false
  const price = estimate(lane, tariff.data, {
    length,
    words: Boolean(words),
    spoken: draft.spoken,
    into: draft.into,
    look: draft.look,
  })
  const known = Boolean(price && file && length !== null)
  const cost = priceLine(lane, tariff.data, price, known)
  const credits =
    price && (price.sure || price.maybe)
      ? price.maybe
        ? `${price.sure}–${price.sure + price.maybe} credits`
        : `${price.sure} credits`
      : ''

  //: What is still missing, in the order it is asked for.
  const missing = script
    ? text.trim()
      ? null
      : 'Write the script first'
    : !file && !reused
      ? 'Drop your video first'
      : deaf && !words
        ? 'Add the subtitle file first'
        : null

  const send = () => {
    if (missing) return setNudge(missing)
    setNudge(null)
    onSend(length, credits)
  }

  const take = (picked: File[]) => {
    const ok = picked.filter((f) => accepts(f, ACCEPTS[lane]))
    setBadFile(
      picked.length && !ok.length
        ? script
          ? 'That is not a picture or a clip.'
          : 'That is not a video. Choose an MP4 or MOV file.'
        : null,
    )
    setNudge(null)
    if (!ok.length) return
    if (script) set({ shots: [...shots, ...ok] })
    else set({ file: ok[0]!, reused: null })
  }

  const drop = {
    onDragOver: (e: DragEvent) => {
      e.preventDefault()
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: DragEvent) => {
      e.preventDefault()
      setOver(false)
      take(Array.from(e.dataTransfer.files ?? []))
    },
  }

  const problem = failed ?? badFile ?? nudge
  const lines = scriptLines(text)

  return (
    <div className="tk-setup">
      <section className="tk-sheet" data-over={over || undefined} aria-label={copy.head} {...drop}>
        <header>
          <h2>{copy.head}</h2>
          <p>{copy.lede}</p>
        </header>

        {fromVideo && !file && !reused ? (
          <div className="tk-drop">
            <button type="button" className="tk-zone" onClick={() => picker.current?.click()}>
              <IconUpload />
              <b>Drop your video here</b>
              <small>
                or <u>browse</u> · MP4 or MOV, up to 4 GB
              </small>
            </button>
            {/* In the box, as the third way in: a pill floating under it read as something else. */}
            {mine.length ? (
              <button type="button" className="tk-mine" onClick={() => setBrowsing(true)}>
                or pick one you uploaded before · {mine.length}
              </button>
            ) : null}
          </div>
        ) : null}

        {fromVideo && (file || reused) ? (
          <div className="tk-file">
            {file ? (
              <Thumb file={file} />
            ) : (
              <span className="tk-th tk-th-none">
                <IconFilm />
              </span>
            )}
            <span>
              {/* Naming is optional and only means something once there is a video, so it lives in the video's row. */}
              <input
                value={text}
                placeholder={file ? file.name.replace(/\.[^.]+$/, '') : reused!.title}
                aria-label="Name it · optional"
                title="Name it, or keep this one"
                maxLength={80}
                onChange={(e) => set({ text: e.target.value })}
              />
              <small>
                {file
                  ? [kindOf(file), sizeOf(file.size), length !== null ? formatLength(length) : null]
                      .filter(Boolean)
                      .join(' · ')
                  : `Already uploaded · ${reused!.length}`}
              </small>
            </span>
            <button
              type="button"
              className="ui-chip"
              onClick={() => {
                set({ file: null, reused: null })
                if (picker.current) picker.current.value = ''
              }}
            >
              Replace
            </button>
          </div>
        ) : null}

        {browsing ? (
          <Uploaded
            videos={mine}
            onPick={(v) => {
              set({ reused: v, file: null })
              setBrowsing(false)
              setNudge(null)
            }}
            onClose={() => setBrowsing(false)}
          />
        ) : null}

        {/* Spoken in → what comes out: leave it and you get the video's own language, change it and it is a translation. */}
        {fromVideo && langs.data ? (
          <div className="tk-pair">
            <Pick
              label="Spoken in"
              value={draft.spoken}
              options={langs.data}
              common={(l) => l.common_source ?? false}
              onChange={(spoken) => set({ spoken })}
              auto
            />
            <Pick
              label={copy.into ?? 'Captions in'}
              value={draft.into}
              options={langs.data.filter((l) => l.can_render)}
              common={(l) => l.common_target ?? false}
              onChange={(into) => set({ into })}
            />
          </div>
        ) : null}

        {script ? (
          <>
            <label className="tk-f">
              <span className="tk-l">
                Script
                {lines ? (
                  <small>
                    {lines} {lines === 1 ? 'line' : 'lines'} · about{' '}
                    {Math.max(1, Math.round(speakMs(text, s.language) / 1000))} s
                  </small>
                ) : null}
              </span>
              <textarea
                className="tk-script"
                autoFocus
                rows={6}
                placeholder="Paste your script. It will be read out, word for word."
                value={text}
                onChange={(e) => {
                  set({ text: e.target.value })
                  setNudge(null)
                }}
              />
            </label>
            <div className="tk-f">
              <span className="tk-l">
                Photos and clips <small>optional · a styled background without them</small>
              </span>
              <span className="tk-pics">
                {shots.map((shot, i) => (
                  <span className="tk-shot" key={`${shot.name}-${i}`}>
                    <Thumb file={shot} />
                    <button
                      type="button"
                      aria-label={`Remove ${shot.name}`}
                      title={`${i + 1}. ${shot.name} — remove`}
                      onClick={() => set({ shots: shots.filter((_, at) => at !== i) })}
                    >
                      <IconClose />
                    </button>
                  </span>
                ))}
                <button type="button" className="ui-chip" onClick={() => picker.current?.click()}>
                  <IconUpload />
                  {shots.length ? 'Add more' : 'Add pictures'}
                </button>
                {mine.length ? (
                  <button type="button" className="ui-chip" onClick={() => setBrowsing(true)}>
                    From your videos
                  </button>
                ) : null}
              </span>
              {shots.length ? (
                <small className="tk-hint">
                  {shots.length} {shots.length === 1 ? 'picture' : 'photos and clips'} · each goes
                  under the line it suits
                </small>
              ) : null}
              {reused ? (
                <small className="tk-hint">
                  Also using {reused.title} · {reused.length}{' '}
                  <button type="button" className="tk-link" onClick={() => set({ reused: null })}>
                    Remove
                  </button>
                </small>
              ) : null}
            </div>
          </>
        ) : null}

        {lane === 'recap' ? (
          <Cards
            label="Told as"
            options={TELLERS.map((t) => ({ id: t.id, name: t.name, hint: t.hint }))}
            value={draft.narrator}
            onChange={(narrator) => set({ narrator })}
          />
        ) : null}
        {/* Offered only where the server can watch, so nobody picks something that is then refused. */}
        {lane === 'recap' && tariff.data?.can_watch ? (
          <Cards
            label="Written from"
            two
            options={LOOKS.map((x) => ({
              id: x.id,
              name: x.name,
              hint:
                x.id === 'watch'
                  ? `${x.hint} · +${tariff.data?.recap_watch_per_minute ?? 2} credits a minute`
                  : x.hint,
            }))}
            value={draft.look}
            onChange={(look) => set({ look })}
          />
        ) : null}

        {/* Not "advanced": with no speech engine this is the only way in, and reading a file is exact where listening guesses. */}
        {fromVideo ? (
          <div className="tk-subs" data-needed={(deaf && !words) || undefined}>
            <span>
              <b>{words ? words.name : 'Already have subtitles?'}</b>
              <small>
                {words
                  ? 'Used instead of listening · costs nothing'
                  : deaf
                    ? 'Needed — this server cannot listen to speech yet'
                    : 'Use your .srt, .vtt or .txt instead of listening. It costs nothing.'}
              </small>
            </span>
            {words ? (
              <button
                type="button"
                className="ui-chip"
                onClick={() => {
                  set({ words: null })
                  if (wordPicker.current) wordPicker.current.value = ''
                }}
              >
                Remove
              </button>
            ) : (
              <button type="button" className="ui-chip" onClick={() => wordPicker.current?.click()}>
                Add the file
              </button>
            )}
          </div>
        ) : null}

        {problem ? (
          <p className="tk-problem" role="alert">
            {problem}
          </p>
        ) : null}

        <footer>
          <span className="tk-cost">{cost}</span>
          <button type="button" className="ui-go" onClick={send} disabled={sending}>
            {sending ? 'Sending…' : copy.go}
          </button>
        </footer>

        <input
          ref={picker}
          type="file"
          hidden
          multiple={script}
          accept={ACCEPTS[lane]}
          onChange={(e) => {
            //: Added to, not replaced: pictures are chosen in several goes, from more than one folder.
            take(Array.from(e.target.files ?? []))
            e.target.value = ''
          }}
        />
        <input
          ref={wordPicker}
          type="file"
          hidden
          accept=".srt,.vtt,.txt,text/plain"
          onChange={(e) => {
            const picked = e.target.files?.[0] ?? null
            if (picked && !isSubtitleFile(picked.name)) {
              e.target.value = ''
              setBadFile('That is not a subtitle file. Choose a .srt, .vtt or .txt file.')
              return
            }
            setBadFile(null)
            setNudge(null)
            set({ words: picked })
          }}
        />
      </section>

      <aside className="tk-how">
        <span className="tk-l">How {TASK_NAME[lane]} works</span>
        <ol>
          {copy.how.map(([b, p]) => (
            <li key={b}>
              <b>{b}</b>
              <span>{p}</span>
            </li>
          ))}
        </ol>
        <p className="tk-note">
          Close the tab at any step — the work keeps going and the video waits in Projects.
        </p>
      </aside>
    </div>
  )
}

const TASK_NAME: Record<Lane, string> = {
  subtitle_only: 'Subtitle',
  dub: 'Dub',
  recap: 'Recap',
  clip_long_video: 'Clip',
  narrate: 'Narrate',
}

/**
 * One language, from what this server can do. A native select: a phone gives a better one than anything drawn here,
 * it works by keyboard and screen reader, and it shows each language in its own script with no font work.
 */
function Pick({
  label,
  value,
  options,
  common,
  onChange,
  auto,
}: {
  label: string
  value: string
  options: LanguageOut[]
  /** Which belong at the top for this side: what people film in is not what they subtitle into. */
  common: (l: LanguageOut) => boolean
  onChange: (code: string) => void
  /** Offer "Detect it for me" — only on the spoken side, since what comes out is always a decision. */
  auto?: boolean
}) {
  const top = options.filter(common)
  const rest = options.filter((l) => !common(l))
  //: Its own name first — a Burmese creator looks for မြန်မာ — then the English for one they do not read.
  const choice = (l: LanguageOut): Choice => ({
    value: l.code,
    label: l.name,
    hint: l.name === l.english ? undefined : l.english,
    lang: l.code,
  })
  const groups: ChoiceGroup[] = [
    {
      choices: [...(auto ? [{ value: AUTO, label: 'Detect it for me' }] : []), ...top.map(choice)],
    },
    ...(rest.length ? [{ label: 'Also available', choices: rest.map(choice) }] : []),
  ]
  return (
    <div className="tk-f">
      <span className="tk-l" aria-hidden="true">
        {label}
      </span>
      <Select
        className="tk-selbtn"
        label={label}
        value={value}
        groups={groups}
        onChange={onChange}
      />
    </div>
  )
}

/** A choice made by its example: a row of cards rather than a menu. */
function Cards<T extends string>({
  label,
  options,
  value,
  onChange,
  two = false,
}: {
  label: string
  options: { id: T; name: string; hint: ReactNode }[]
  value: T
  onChange: (id: T) => void
  two?: boolean
}) {
  return (
    <div className="tk-f">
      <span className="tk-l">{label}</span>
      <div className="tk-cards" data-two={two || undefined} role="radiogroup" aria-label={label}>
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            role="radio"
            aria-checked={value === o.id}
            onClick={() => onChange(o.id)}
          >
            <b>{o.name}</b>
            <small>{o.hint}</small>
          </button>
        ))}
      </div>
    </div>
  )
}

/** The videos already uploaded, to pick one instead of uploading it again. Searchable: a creator may have hundreds. */
function Uploaded({
  videos,
  onPick,
  onClose,
}: {
  videos: Reused[]
  onPick: (v: Reused) => void
  onClose: () => void
}) {
  const [find, setFind] = useState('')
  const shown = videos.filter((v) => v.title.toLowerCase().includes(find.trim().toLowerCase()))
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [onClose])
  return (
    <div className="tk-uploaded" role="dialog" aria-label="Your videos">
      <header>
        <b>Your videos</b>
        {videos.length > 6 ? (
          <input
            value={find}
            placeholder="Find a video"
            aria-label="Find a video"
            onChange={(e) => setFind(e.target.value)}
          />
        ) : null}
        <button type="button" className="tk-x" aria-label="Close" onClick={onClose}>
          <IconClose />
        </button>
      </header>
      <ul>
        {shown.map((v) => (
          <li key={v.assetId}>
            <button type="button" onClick={() => onPick(v)}>
              <IconFilm />
              <b>{v.title}</b>
              <small>{v.length}</small>
            </button>
          </li>
        ))}
        {!shown.length ? <li className="tk-none">Nothing called “{find.trim()}”.</li> : null}
      </ul>
    </div>
  )
}

/**
 * A look at a picked file. An object URL, not a data URL — the file can be a gigabyte — revoked when it goes, because
 * each one holds the whole file in memory until it is.
 */
export function Thumb({ file }: { file: File }) {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!file.type.startsWith('image/') && !file.type.startsWith('video/')) return
    const made = URL.createObjectURL(file)
    setUrl(made)
    return () => {
      URL.revokeObjectURL(made)
      setUrl(null)
    }
  }, [file])
  if (url && file.type.startsWith('video/'))
    return <video className="tk-th" src={`${url}#t=0.1`} muted preload="metadata" />
  if (url) return <img className="tk-th" src={url} alt="" />
  return (
    <span className="tk-th tk-th-none">
      <IconFilm />
    </span>
  )
}

const kindOf = (file: File) =>
  file.type.startsWith('video/') ? 'Video' : file.type.startsWith('image/') ? 'Picture' : 'File'

/** How long a picked video runs, read off the file on this device — null until known. */
export function useFileLength(file: File | null): number | null {
  const [ms, setMs] = useState<number | null>(null)
  useEffect(() => {
    setMs(null)
    if (!file || !file.type.startsWith('video/')) return
    const url = URL.createObjectURL(file)
    const probe = document.createElement('video')
    probe.preload = 'metadata'
    probe.onloadedmetadata = () => {
      if (Number.isFinite(probe.duration)) setMs(Math.round(probe.duration * 1000))
    }
    probe.src = url
    return () => URL.revokeObjectURL(url)
  }, [file])
  return ms
}

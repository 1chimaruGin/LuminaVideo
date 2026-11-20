/**
 * Voice Changer: a recording said again in one of Lumina's voices or the creator's own — the
 * same words, each part where it was said, so it still fits the video.
 *
 * Drop a file or record one; choose the language it is in and the voice; the result is heard
 * against the original, downloaded, and fixed a part at a time like a Text to Speech reading.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import type { LanguageOut, UploadOut, VoiceOut } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useChange, useChanged, useUpload, useVoices } from '../../api/queries'
import { fileFor, Recorder } from '../../app/recorder'
import { ago, formatLength } from '../../app/time'
import { Select } from '../../ui/Select'
import { Play } from './audio'
import { Reading } from './Speech'
import { bareName, languageGroups, nameOf, VoicePick } from './voices'
import './tts.css'

/** The voices a recording can be changed into: Lumina's, and the creator's own. */
function ours(voices: VoiceOut[]): VoiceOut[] {
  return voices.filter((v) => !v.unavailable && (v.mine || v.house))
}

export function Changer({
  language,
  languages,
  onLanguage,
}: {
  language: string
  languages: LanguageOut[]
  onLanguage: (code: string) => void
}) {
  const voices = useVoices(language)
  const changed = useChanged()
  const change = useChange()
  const upload = useUpload()
  const [source, setSource] = useState<UploadOut | null>(null)
  const [voice, setVoice] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const all = useMemo(() => ours(voices.data ?? []), [voices.data])
  const everyVoice = voices.data ?? []
  const chosen = all.find((v) => v.id === voice) ?? null

  useEffect(() => {
    if (!all.length) return
    if (!voice || !all.some((v) => v.id === voice))
      setVoice((all.find((v) => v.house) ?? all[0]!).id)
  }, [all, voice])

  const minutes = source ? Math.max(1, Math.ceil(source.duration_ms / 60_000)) : 1
  const price = chosen && source ? minutes * (chosen.per_minute ?? 0) : null
  const names = new Map(everyVoice.map((v) => [v.id, nameOf(v)]))
  const nameFor = (id: string) => names.get(id) ?? bareName(id)
  const languageName = (code: string) => languages.find((l) => l.code === code)?.name ?? code

  const take = async (file: File) => {
    setProblem(null)
    try {
      setSource(await upload.mutateAsync(file))
    } catch (err) {
      setProblem(messageOf(err, 'That file could not be added. Try another.'))
    }
  }

  const go = () => {
    if (!source || !voice || change.isPending) return
    setProblem(null)
    change.mutate(
      { asset_id: source.asset_id, language, voice, name: source.filename },
      {
        onSuccess: (made) => {
          setOpen(made.id)
          setSource(null)
        },
        onError: (err) => setProblem(messageOf(err, 'That could not be started. Try again.')),
      },
    )
  }

  const list = changed.data ?? []
  const shown = list.find((x) => x.id === open) ?? list[0] ?? null
  const rest = list.filter((x) => x !== shown)

  return (
    <div className="tts">
      <section
        className="tts-comp"
        aria-label="Your recording"
        data-drag={dragging || undefined}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          const file = e.dataTransfer.files[0]
          if (file) void take(file)
        }}
      >
        {source ? (
          <div className="tts-src">
            <Play
              id={`source:${source.asset_id}`}
              src={assetUrl(source.asset_id)}
              label="your recording"
              size="line"
            />
            <span className="tts-src-t">
              <b>{source.filename || 'Your recording'}</b>
              <small>{formatLength(source.duration_ms)}</small>
            </span>
            <button type="button" className="tts-link" onClick={() => setSource(null)}>
              Replace
            </button>
          </div>
        ) : (
          <Take
            busy={upload.isPending}
            onFile={(f) => void take(f)}
            onPick={() => picker.current?.click()}
          />
        )}
        <input
          ref={picker}
          type="file"
          accept="audio/*,video/*"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) void take(file)
            e.target.value = ''
          }}
        />
        <p className="tts-note">
          The same words and timing come back in the voice you choose, so it still fits your video.
        </p>
        <div className="tts-ctl">
          <Select
            className="vx-langbtn tts-lang"
            label="Spoken in"
            value={language}
            groups={languageGroups(languages)}
            onChange={onLanguage}
          />
          <VoicePick voices={all} value={voice} language={language} onPick={setVoice} detail />
          <span className="tts-sp" />
          <button
            type="button"
            className="ui-go tts-go"
            disabled={!source || !voice || change.isPending}
            onClick={go}
          >
            {change.isPending ? 'Starting…' : 'Change voice'}
            {price ? <em>{price} credits</em> : null}
          </button>
        </div>
      </section>
      {problem ? (
        <p className="vx-problem" role="alert">
          {problem}
        </p>
      ) : null}
      {!all.length && voices.isSuccess ? (
        <p className="vx-quiet">
          None of our voices speaks {languageName(language)} yet. Make your own in Voice Creation.
        </p>
      ) : null}

      {shown ? (
        <Reading
          key={shown.id}
          made={shown}
          voiceName={nameFor(shown.voice)}
          languageName={languageName(shown.language)}
          perMinute={everyVoice.find((v) => v.id === shown.voice)?.per_minute ?? 0}
          fresh={shown === list[0] && Date.now() - Date.parse(shown.created_at) < 3 * 60_000}
        />
      ) : changed.isSuccess ? (
        <p className="vx-quiet tts-empty">
          What you change appears here, to compare with the original, fix a part or download.
        </p>
      ) : null}

      {rest.length ? (
        <div className="tts-rest">
          {rest.map((x) => (
            <div key={x.id} className="tts-row">
              {x.status === 'ready' && x.asset_id ? (
                <Play
                  id={`speech:${x.asset_id}`}
                  src={assetUrl(x.asset_id)}
                  label="this recording"
                  size="line"
                />
              ) : (
                <span className="tts-dot" aria-hidden="true" />
              )}
              <button type="button" className="tts-row-t" onClick={() => setOpen(x.id)}>
                <b>{x.source_name}</b>
                <small>
                  In {nameFor(x.voice)} ·{' '}
                  {x.status === 'reading'
                    ? 'Being made…'
                    : x.status === 'failed'
                      ? 'Could not be made'
                      : formatLength(x.duration_ms)}{' '}
                  · {ago(x.created_at)}
                </small>
              </button>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** Where a recording comes in: dropped, chosen, or recorded here. */
function Take({
  busy,
  onFile,
  onPick,
}: {
  busy: boolean
  onFile: (file: File) => void
  onPick: () => void
}) {
  const rec = useRef<Recorder | null>(null)
  const [recording, setRecording] = useState(false)
  const [level, setLevel] = useState(0)
  const [seconds, setSeconds] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    if (!recording) return
    const t = window.setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(t)
  }, [recording])
  useEffect(() => () => rec.current?.release(), [])

  const start = async () => {
    setProblem(null)
    const r = new Recorder()
    rec.current = r
    try {
      await r.start(setLevel)
      setSeconds(0)
      setRecording(true)
    } catch {
      r.release()
      setProblem('No microphone found. Allow it, or drop a recording instead.')
    }
  }
  const stop = async () => {
    const r = rec.current
    if (!r) return
    setRecording(false)
    onFile(fileFor(await r.stop()))
  }

  return (
    <div className="tts-drop">
      {recording ? (
        <>
          <span className="tts-lvl" aria-hidden="true">
            <i style={{ width: `${Math.round(level * 100)}%` }} />
          </span>
          <button type="button" className="tts-rec tts-rec-on" onClick={() => void stop()}>
            Stop · {formatLength(seconds * 1000)}
          </button>
        </>
      ) : (
        <>
          <b>{busy ? 'Adding your recording…' : 'Drop a recording here'}</b>
          <small>Audio or video, up to 10 minutes.</small>
          <span className="tts-drop-acts">
            <button type="button" className="ui-chip" disabled={busy} onClick={onPick}>
              Choose a file
            </button>
            {Recorder.supported() ? (
              <button
                type="button"
                className="ui-chip"
                disabled={busy}
                onClick={() => void start()}
              >
                Record
              </button>
            ) : null}
          </span>
        </>
      )}
      {problem ? <p className="vx-problem">{problem}</p> : null}
    </div>
  )
}

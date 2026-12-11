/**
 * The creator's own voice over a subtitled video: their commentary, recorded here, uploaded,
 * or typed and spoken in a voice they pick — at the moments they choose. What turns a
 * translated episode into their own take on it.
 *
 * Each piece sits at a moment of the finished video, like the music. While one plays the
 * video's sound is turned down, not off (`under_voiceover`), so the drama is still there under
 * the creator; the export mixes it exactly as the preview plays it (`useVoiceOvers`). A piece
 * can instead freeze the picture on its moment while it plays (`freeze`): the video waits for
 * the creator and carries on after, that much longer. A typed piece can show its words on the
 * picture while it is heard (`show_text`): a text layer the server keeps in step with it.
 *
 * Typed words are spoken by a job, as Text to Speech is: the piece is on the list at once,
 * "Speaking…" until its sound is ready — a trained voice can take minutes to wake.
 */
import { useEffect, useMemo, useRef, useState } from 'react'

import type { VoiceOver, VoiceOverSayIn } from '@lumina/client'

import { messageOf, shortfallOf } from '../../../api/errors'
import { useVoices } from '../../../api/queries'
import { grouped, nameOf, voiceLine } from '../../../features/voice/voices'
import { Select } from '../../../ui/Select'
import { formatPosition } from '../../time'
import { pickVoice as pick } from './model'
import { SliderField } from './panels'

type Recording = { recorder: MediaRecorder; at: number; started: number }

/** Words being written to be spoken: a new piece at `at`, or the piece `id` said again. */
type Draft = Omit<VoiceOverSayIn, 'voice'> & { voice: string | null }

/** The most a typed voice-over says (`VOICEOVER_CHARS` on the server). */
const MOST_CHARS = 300

export function VoiceOverPanel({
  pieces,
  floor,
  adding,
  language,
  voiceId,
  saying,
  playhead,
  onAdd,
  onSay,
  onChange,
  onFloor,
  onSeek,
}: {
  pieces: readonly VoiceOver[]
  /** How loud the video's sound stays under the voice, 0 to 1. */
  floor: number
  adding: boolean
  /** What typed words are spoken in: the language the video is subtitled into. */
  language: string
  /** The project's own voice, if it has one: offered first for typed words. */
  voiceId: string | null
  saying: boolean
  /** Where the playhead is now, in the finished video — read when a piece is added or moved. */
  playhead: () => number
  /** A recording or a file, to go at `atMs`. Never rejects: the caller says a failure. */
  onAdd: (file: File, atMs: number) => void
  /** Typed words to be spoken and put on the mix. Rejects with why they could not be. */
  onSay: (body: VoiceOverSayIn) => Promise<void>
  onChange: (pieces: VoiceOver[]) => void
  onFloor: (floor: number) => void
  onSeek: (ms: number) => void
}) {
  const [recording, setRecording] = useState<Recording | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [elapsed, setElapsed] = useState(0)
  const [draft, setDraft] = useState<Draft | null>(null)
  //: The voice and pace last spoken in, so a second comment sounds like the first.
  const last = useRef<{ voice: string | null; speed: number }>({ voice: null, speed: 1 })

  //: The time on the button while recording, so the creator can see it is listening.
  useEffect(() => {
    if (!recording) return
    const t = setInterval(() => setElapsed(Date.now() - recording.started), 200)
    return () => clearInterval(t)
  }, [recording])
  //: A recording left running when the panel goes is stopped, and the microphone let go.
  const live = useRef<Recording | null>(null)
  live.current = recording
  useEffect(() => () => live.current?.recorder.stop(), [])

  const record = async () => {
    setProblem(null)
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      setProblem('The microphone could not be used. Allow it for this site, or upload a file.')
      return
    }
    const recorder = new MediaRecorder(stream)
    const chunks: Blob[] = []
    const at = playhead()
    recorder.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data)
    }
    recorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop())
      setRecording(null)
      setElapsed(0)
      const type = recorder.mimeType || 'audio/webm'
      if (!chunks.length) return
      //: WebM in Chrome and Firefox, MP4 in Safari: the server decodes either.
      const ext = type.includes('mp4') ? 'm4a' : 'webm'
      const file = new File(chunks, `Voice at ${formatPosition(at).replace(':', '.')}.${ext}`, {
        type: type.split(';')[0],
      })
      onAdd(file, at)
    }
    recorder.start()
    setRecording({ recorder, at, started: Date.now() })
  }

  const write = () => {
    setProblem(null)
    setDraft({
      at_ms: Math.max(0, Math.round(playhead())),
      text: '',
      voice: last.current.voice,
      speed: last.current.speed,
      freeze: false,
      show_text: true,
    })
  }
  const rewrite = (p: VoiceOver) =>
    setDraft({
      id: p.id,
      at_ms: p.at_ms,
      text: p.text ?? '',
      voice: p.voice || last.current.voice,
      speed: p.speed ?? 1,
      freeze: p.freeze ?? false,
      show_text: p.show_text ?? true,
    })

  const sorted = [...pieces].sort((a, b) => a.at_ms - b.at_ms)
  const change = (id: string, patch: Partial<VoiceOver>) =>
    onChange(pieces.map((p) => (p.id === id ? { ...p, ...patch } : p)))

  return (
    <section className="ed-layers ed-music ed-voiceovers" aria-label="Your voice">
      <header>
        <b>Your voice</b>
        {problem ? (
          <small role="alert" data-bad>
            {problem}
          </small>
        ) : (
          <small>
            {recording
              ? `Recording at ${formatPosition(recording.at)} — ${formatPosition(elapsed)}`
              : 'Your commentary, at the playhead'}
          </small>
        )}
        {recording ? (
          <button type="button" data-live onClick={() => recording.recorder.stop()}>
            ■ Stop
          </button>
        ) : (
          <>
            <button type="button" disabled={adding || draft !== null} onClick={write}>
              + Text
            </button>
            <button type="button" disabled={adding} onClick={() => void record()}>
              ● Record
            </button>
            <label className="ed-music-pick" data-busy={adding || undefined}>
              {adding ? 'Adding…' : '+ File'}
              <input
                type="file"
                accept="audio/*"
                hidden
                disabled={adding}
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) onAdd(file, playhead())
                  e.target.value = ''
                }}
              />
            </label>
          </>
        )}
      </header>
      {recording ? (
        <small className="ed-card-note">
          Use headphones, so the video’s sound is not recorded with you.
        </small>
      ) : null}
      {draft ? (
        <SayForm
          key={draft.id ?? 'new'}
          draft={draft}
          language={language}
          voiceId={voiceId}
          saying={saying}
          onCancel={() => setDraft(null)}
          onSay={async (body) => {
            await onSay(body)
            last.current = { voice: body.voice, speed: body.speed ?? 1 }
            setDraft(null)
          }}
        />
      ) : null}
      {sorted.length ? (
        <div className="ed-dubmix">
          <SliderField
            label="Video sound under your voice"
            name="Video sound under your voice"
            unit="%"
            value={Math.round(floor * 100)}
            min={0}
            max={100}
            barMin={0}
            barMax={100}
            step={5}
            ticks={[0, 25, 50, 75, 100]}
            onChange={(pct) => onFloor(pct / 100)}
          />
          <ol className="ed-voiceover-list" aria-label="Your voice-overs">
            {sorted.map((p) => (
              <li key={p.id} className="ed-voiceover">
                <div className="ed-voiceover-head">
                  <button type="button" title="Go to it" onClick={() => onSeek(p.at_ms)}>
                    {formatPosition(p.at_ms, true)}
                  </button>
                  <span title={p.name || undefined}>
                    {p.job
                      ? 'Speaking…'
                      : (p.duration_ms ?? 0) > 0
                        ? `${((p.duration_ms ?? 0) / 1000).toFixed(1)}s`
                        : ''}
                    {p.freeze ? ' · picture frozen' : ''}
                  </span>
                  <button
                    type="button"
                    title="Put it where the playhead is"
                    onClick={() => change(p.id, { at_ms: Math.max(0, Math.round(playhead())) })}
                  >
                    Move here
                  </button>
                  <button
                    type="button"
                    onClick={() => onChange(pieces.filter((x) => x.id !== p.id))}
                  >
                    Delete
                  </button>
                </div>
                {p.text ? (
                  <div className="ed-voiceover-words">
                    <p lang={language}>{p.text}</p>
                    <button
                      type="button"
                      disabled={draft !== null || Boolean(p.job)}
                      onClick={() => rewrite(p)}
                    >
                      Edit words
                    </button>
                  </div>
                ) : null}
                {p.job ? (
                  <small className="ed-card-note" role="status">
                    You can keep editing. A trained voice can take a few minutes to wake.
                  </small>
                ) : null}
                {p.error && !p.job ? (
                  <div className="ed-voiceover-failed" role="alert">
                    <small data-bad>{p.error}</small>
                    {p.text && p.voice ? (
                      <button
                        type="button"
                        onClick={() =>
                          void onSay({
                            id: p.id,
                            at_ms: p.at_ms,
                            text: p.text ?? '',
                            voice: p.voice ?? '',
                            speed: p.speed ?? 1,
                            freeze: p.freeze ?? false,
                            show_text: p.show_text ?? true,
                          }).catch((err) =>
                            setProblem(messageOf(err, 'That could not be spoken. Try again.')),
                          )
                        }
                      >
                        Try again
                      </button>
                    ) : null}
                  </div>
                ) : null}
                {p.text ? (
                  <label className="ed-dubmix-fade">
                    <input
                      type="checkbox"
                      checked={p.show_text === true}
                      onChange={(e) => change(p.id, { show_text: e.target.checked })}
                    />
                    Show the words on screen
                  </label>
                ) : null}
                <label className="ed-dubmix-fade">
                  <input
                    type="checkbox"
                    checked={p.freeze === true}
                    onChange={(e) => change(p.id, { freeze: e.target.checked })}
                  />
                  Freeze the picture while it plays
                </label>
                <SliderField
                  label="Volume"
                  name={`Volume of the voice-over at ${formatPosition(p.at_ms)}`}
                  unit="%"
                  value={Math.round((p.volume ?? 1) * 100)}
                  min={0}
                  max={200}
                  barMin={0}
                  barMax={200}
                  step={5}
                  ticks={[0, 50, 100, 150, 200]}
                  onChange={(pct) => change(p.id, { volume: pct / 100 })}
                />
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </section>
  )
}

/**
 * Words to be spoken, the voice and pace they are said in, and whether they show and freeze
 * the picture. Handed to a job that speaks them; the piece is on the list meanwhile.
 */
function SayForm({
  draft,
  language,
  voiceId,
  saying,
  onCancel,
  onSay,
}: {
  draft: Draft
  language: string
  voiceId: string | null
  saying: boolean
  onCancel: () => void
  onSay: (body: VoiceOverSayIn) => Promise<void>
}) {
  const voices = useVoices(language)
  const usable = useMemo(() => (voices.data ?? []).filter((v) => !v.unavailable), [voices.data])
  const [d, setD] = useState(draft)
  const [problem, setProblem] = useState<string | null>(null)
  //: The voice asked for, or the video's own, or the creator's, or the library's first.
  const voice = pick(usable, [d.voice, voiceId])
  const chosen = usable.find((v) => v.id === voice) ?? null

  const go = async () => {
    if (!voice || !d.text.trim() || saying) return
    setProblem(null)
    try {
      await onSay({ ...d, text: d.text.trim(), voice })
    } catch (err) {
      const short = shortfallOf(err)
      setProblem(
        short
          ? `${short.short_by} credits short.`
          : messageOf(err, 'That could not be spoken just now. Try again.'),
      )
    }
  }

  return (
    <div
      className="ed-say"
      aria-label={draft.id ? 'Edit the words' : 'Words to speak'}
      role="group"
    >
      <textarea
        lang={language}
        value={d.text}
        maxLength={MOST_CHARS}
        rows={3}
        autoFocus
        placeholder={`What you want to say at ${formatPosition(d.at_ms ?? 0)}`}
        aria-label="Words to speak"
        onChange={(e) => setD({ ...d, text: e.target.value })}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) void go()
          if (e.key === 'Escape') onCancel()
        }}
      />
      <div className="ed-say-voice">
        <span>Voice</span>
        {usable.length ? (
          <Select
            className="ed-sel"
            label="Voice"
            value={voice ?? ''}
            groups={grouped(usable).map(([label, vs]) => ({
              label,
              choices: vs.map((v) => ({
                value: v.id,
                label: nameOf(v),
                hint: voiceLine(v, false),
              })),
            }))}
            onChange={(id) => setD({ ...d, voice: id })}
          />
        ) : (
          <small>
            {voices.isLoading ? 'Finding voices…' : 'No voice speaks this language here yet.'}
          </small>
        )}
      </div>
      <SliderField
        label="Pace"
        name="Pace of the spoken words"
        unit="%"
        value={Math.round((d.speed ?? 1) * 100)}
        min={50}
        max={200}
        barMin={50}
        barMax={200}
        step={5}
        ticks={[50, 100, 150, 200]}
        onChange={(pct) => setD({ ...d, speed: pct / 100 })}
      />
      <label className="ed-dubmix-fade">
        <input
          type="checkbox"
          checked={d.show_text ?? true}
          onChange={(e) => setD({ ...d, show_text: e.target.checked })}
        />
        Show the words on screen
      </label>
      <label className="ed-dubmix-fade">
        <input
          type="checkbox"
          checked={d.freeze ?? false}
          onChange={(e) => setD({ ...d, freeze: e.target.checked })}
        />
        Freeze the picture while it plays
      </label>
      {problem ? (
        <small role="alert" data-bad>
          {problem}
        </small>
      ) : null}
      <div className="ed-say-go">
        <small>
          {chosen
            ? chosen.per_minute
              ? `${chosen.per_minute} credits a minute of speech`
              : 'No charge in this voice'
            : ''}
        </small>
        <button type="button" disabled={saying} onClick={onCancel}>
          Cancel
        </button>
        <button
          type="button"
          className="chip primary"
          disabled={saying || !voice || !d.text.trim()}
          onClick={() => void go()}
        >
          {saying ? 'Sending…' : draft.id ? 'Say it again' : 'Speak it'}
        </button>
      </div>
    </div>
  )
}

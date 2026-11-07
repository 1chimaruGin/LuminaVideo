/**
 * The start bar: give it anything, and it says what can be made from it.
 *
 * Drop or pick a video and it offers the four things a video can become. Type a few sentences
 * and it offers to narrate them; a short line is a topic, for a Series episode. A link is
 * answered honestly — Lumina cannot fetch one yet. Whatever was given travels into the task's
 * form, so nothing is asked for twice.
 */
import { useEffect, useRef, useState, type DragEvent } from 'react'

import type { Studio } from '../../app/live'
import { IconClose, IconUpload } from '../../ui/icons'
import { offersFor, readStart, type Reading } from './start'
import { OFFERS, startTask } from './tasks'

export function StartBar({ s }: { s: Studio }) {
  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const reading = readStart(text, file)
  const lengthMs = useVideoLength(reading.kind === 'video' ? reading.file : null)
  const offers = offersFor(reading, lengthMs)

  const begin = (task: string) => {
    startTask(s, task, { file, text: text.trim() })
  }

  const submit = () => {
    setNote(null)
    if (reading.kind === 'empty') {
      input.current?.focus()
      setNote('Type a topic or a script, or drop a video here.')
    } else if (offers.length === 1) {
      begin(offers[0]!)
    } else if (offers.length > 1) {
      setNote('Choose what to make from it, below.')
    }
  }

  const drop = {
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes('Files')) return
      e.preventDefault()
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: DragEvent) => {
      e.preventDefault()
      setOver(false)
      const dropped = e.dataTransfer.files?.[0]
      if (dropped) take(dropped)
    },
  }
  const take = (picked: File | undefined) => {
    if (!picked) return
    setFile(picked)
    setNote(null)
  }

  return (
    <div className="hm-start" {...drop}>
      <form
        className="hm-ask"
        data-over={over || undefined}
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <button
          type="button"
          className="ui-round"
          aria-label="Choose a video or picture"
          onClick={() => picker.current?.click()}
        >
          <IconUpload />
        </button>
        <input
          ref={picker}
          type="file"
          accept="video/*,image/*"
          hidden
          onChange={(e) => {
            take(e.target.files?.[0])
            e.target.value = ''
          }}
        />
        {file ? (
          <span className="hm-file">
            <b>{file.name}</b>
            <small>{sizeOf(file.size)}</small>
            <button type="button" aria-label="Remove the file" onClick={() => setFile(null)}>
              <IconClose />
            </button>
          </span>
        ) : null}
        <input
          ref={input}
          className="hm-ask-text"
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            setNote(null)
          }}
          aria-label="A topic, a script, or a name for your video"
          placeholder={file ? 'Name it (optional)' : 'Drop a video, or type a topic or a script'}
        />
        <button type="submit" className="ui-go hm-go">
          Start
        </button>
      </form>
      <Offers reading={reading} offers={offers} onPick={begin} />
      {note ? (
        <p className="hm-note" role="status">
          {note}
        </p>
      ) : null}
    </div>
  )
}

/** What the bar has understood, and the tasks it can become — one press each. */
function Offers({
  reading,
  offers,
  onPick,
}: {
  reading: Reading
  offers: string[]
  onPick: (task: string) => void
}) {
  const said =
    reading.kind === 'video'
      ? 'A video. Make it into:'
      : reading.kind === 'picture'
        ? 'A picture. Narrate a script over it:'
        : reading.kind === 'script'
          ? `A script, ${countLines(reading.text)}. Make it into:`
          : reading.kind === 'topic'
            ? 'A topic. Make it into:'
            : reading.kind === 'link'
              ? 'Lumina can’t open links yet. Download the video, then drop the file here.'
              : reading.kind === 'unknown-file'
                ? 'Lumina can’t use this file. Drop a video or a picture.'
                : null
  if (!said) return null
  return (
    <div className="hm-offers" aria-live="polite">
      <span>{said}</span>
      {offers.map((id) => {
        const t = OFFERS.find((x) => x.id === id)
        if (!t) return null
        return (
          <button key={id} type="button" className="hm-offer" onClick={() => onPick(id)}>
            <t.icon />
            <b>{t.name}</b>
            <small>{t.soon ? 'Soon' : t.line}</small>
          </button>
        )
      })}
    </div>
  )
}

function countLines(text: string): string {
  const n = text.split(/(?<=[.!?။。！？])\s*|\n+/).filter((x) => x.trim()).length
  return n === 1 ? '1 line' : `${n} lines`
}

function sizeOf(bytes: number): string {
  return bytes >= 1e9
    ? `${(bytes / 1e9).toFixed(1)} GB`
    : bytes >= 1e6
      ? `${Math.round(bytes / 1e6)} MB`
      : `${Math.max(1, Math.round(bytes / 1e3))} KB`
}

/**
 * How long a picked video is, read by the browser from the file's own header — so a long one
 * can be offered for splitting first. Null until read, and for a file the browser cannot read.
 */
function useVideoLength(file: File | null): number | null {
  const [ms, setMs] = useState<number | null>(null)
  useEffect(() => {
    setMs(null)
    if (!file) return
    const url = URL.createObjectURL(file)
    const probe = document.createElement('video')
    probe.preload = 'metadata'
    probe.onloadedmetadata = () => {
      if (Number.isFinite(probe.duration)) setMs(Math.round(probe.duration * 1000))
    }
    probe.src = url
    return () => {
      probe.removeAttribute('src')
      probe.load()
      URL.revokeObjectURL(url)
    }
  }, [file])
  return ms
}

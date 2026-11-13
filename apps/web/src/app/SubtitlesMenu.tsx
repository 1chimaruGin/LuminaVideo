/**
 * The words as a file: SRT, VTT or plain text, per language.
 *
 * Platforms take subtitles as a file beside the video — a viewer can turn them on, they are
 * searchable, and another language does not need the video made again — and after the
 * transcript has been corrected, translated and paced, the words are often the most worked-on
 * thing in the project. Timed to the finished video, so the file lines up with the export.
 */
import { useEffect, useRef, useState } from 'react'

import { downloadSubtitles } from '../api/client'
import { messageOf } from '../api/errors'
import { useChannel, useLanguages } from '../api/queries'
import { IconDownload } from './icons'

const FORMATS = [
  ['srt', 'SRT', 'What nearly every platform takes'],
  ['vtt', 'VTT', 'For the web, and the platforms that ask for it'],
  ['txt', 'TXT', 'Just the words, a line each'],
] as const

export function SubtitlesMenu({
  projectId,
  title,
  languages,
}: {
  projectId: string
  /** The video's name — files are saved as "<title> <language>.srt". */
  title: string
  /** The languages there are words in: each burnt-in track, then the one spoken. */
  languages: string[]
}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const root = useRef<HTMLDivElement>(null)
  const langs = useLanguages()
  //: The rows the captions are set in (the identity kit), so the file holds the subtitles
  //: the export shows: on one row, a long line as its pieces.
  const rows: 1 | 2 = useChannel().data?.identity?.caption_rows === 1 ? 1 : 2
  const nameOf = (code: string) => {
    const l = langs.data?.find((x) => x.code === code)
    return l ? (l.name === l.english ? l.name : `${l.name} · ${l.english}`) : code
  }

  //: Closed by a click anywhere else, as a menu is.
  useEffect(() => {
    if (!open) return
    const away = (e: PointerEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener('pointerdown', away)
    return () => window.removeEventListener('pointerdown', away)
  }, [open])

  const save = async (format: 'srt' | 'vtt' | 'txt', language: string) => {
    const key = `${format}:${language}`
    setBusy(key)
    setProblem(null)
    try {
      await downloadSubtitles(projectId, format, language, `${title} ${language}`, rows)
    } catch (e) {
      setProblem(messageOf(e, 'The subtitles could not be made.'))
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="subs-menu" ref={root}>
      <button
        type="button"
        className="btn"
        aria-expanded={open}
        onClick={() => setOpen((was) => !was)}
        title="Download the words as a subtitle or text file"
      >
        <IconDownload size={17} />
        Subtitles
        <i aria-hidden="true">▾</i>
      </button>
      {open ? (
        <div className="subs-menu-list" role="menu" aria-label="Download subtitles">
          {languages.map((code) => (
            <div key={code} className="subs-menu-row">
              <span>{nameOf(code)}</span>
              {FORMATS.map(([format, label, hint]) => (
                <button
                  key={format}
                  type="button"
                  role="menuitem"
                  title={hint}
                  disabled={busy !== null}
                  onClick={() => void save(format, code)}
                >
                  {busy === `${format}:${code}` ? '…' : label}
                </button>
              ))}
            </div>
          ))}
          <small>Timed to the finished video — trims and cuts included.</small>
          {problem ? <p className="subs-menu-problem">{problem}</p> : null}
        </div>
      ) : null}
    </div>
  )
}

/**
 * A video's name on its card, renamed in place: the pencil beside it turns it into a box —
 * Enter or leaving keeps what was typed, Escape puts it back. (A click on the name opens the
 * video, as anywhere on the card does.)
 *
 * On the cards because that is where people look for it. Renaming lived only in the editor's
 * header, behind a name that did not look pressable, so it read as not possible at all.
 */
import { useRef, useState } from 'react'

import type { ProjectOut } from '@lumina/client'
import { useRenameProject } from '../api/queries'
import { IconPencil } from './icons'

export function VideoTitle({ project }: { project: ProjectOut }) {
  const rename = useRenameProject(project.id)
  const [draft, setDraft] = useState<string | null>(null)
  //: Set once the box has answered, so the blur after Enter or Escape does not answer again.
  const settled = useRef(false)
  const start = () => {
    settled.current = false
    setDraft(project.title)
  }
  const done = (keep: boolean) => {
    if (settled.current || draft === null) return
    settled.current = true
    const title = draft.trim()
    if (keep && title && title !== project.title) rename.mutate(title)
    setDraft(null)
  }

  if (draft !== null) {
    return (
      <input
        className="vt-input"
        aria-label="Video name"
        value={draft}
        maxLength={80}
        autoFocus
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => done(true)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') done(true)
          if (e.key === 'Escape') done(false)
        }}
      />
    )
  }
  return (
    <span className="vt">
      <b>{project.title}</b>
      <button
        type="button"
        className="vt-edit"
        aria-label={`Rename ${project.title}`}
        title="Rename"
        onClick={(e) => {
          e.stopPropagation()
          start()
        }}
      >
        <IconPencil size={13} />
      </button>
    </span>
  )
}

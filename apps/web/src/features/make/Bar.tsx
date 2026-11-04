/**
 * The bar over every step of a task: back, the task and the video's name, its steps, whether everything is saved, and
 * the one button that moves it on.
 *
 * Any step the video has reached can be gone back to and forward to again — going back to fix a word must not lock the
 * editor it came from. A step not reached yet stays shut; there is nothing in it yet.
 */
import { useEffect, useState, type ReactNode } from 'react'
import { useIsMutating } from '@tanstack/react-query'

import type { Screen } from '../../app/data'
import type { Studio } from '../../app/live'
import { LANE_NAMES, LANE_STEPS, reachedOf, rememberReached } from '../../app/steps'
import { IconBack, IconCheck } from '../../ui/icons'
import { TASKS } from '../home/tasks'

/** The task's steps, the one on screen, and how far the video has got — the old header's rules, kept. */
export function useSteps(s: Studio, here: Screen) {
  const steps = LANE_STEPS[s.recipe] ?? []
  const first = steps.findIndex(([, screen]) => screen === here)
  //: The editor is two steps at once on a dub — Voice until there is a voice, then Edit.
  const furthestHere = steps.reduce((at, [, screen], i) => (screen === here ? i : at), -1)
  const now = s.progress.voice === 'done' ? furthestHere : first
  const [stored, setStored] = useState(() => reachedOf(s.projectId))
  useEffect(() => setStored(reachedOf(s.projectId)), [s.projectId])
  useEffect(() => {
    if (s.projectId && furthestHere > stored) {
      rememberReached(s.projectId, furthestHere)
      setStored(furthestHere)
    }
  }, [s.projectId, furthestHere, stored])
  //: The furthest step whose work exists: a voice ticks Voice, an export ticks Edit and Export.
  const voiceAt = steps.findIndex(([label]) => /voice/i.test(label))
  const finished =
    s.exported?.state === 'done' ? steps.length - 1 : s.progress.voice === 'done' ? voiceAt : -1
  return { steps, now, finished, reached: Math.max(now, furthestHere, stored, finished) }
}

/** "Dub · English → Thai · 0:24": the task, the languages, the length. */
export function videoMeta(s: Studio): string {
  const name = (code: string | null | undefined) => {
    if (!code || code === 'auto') return ''
    try {
      return new Intl.DisplayNames(['en'], { type: 'language' }).of(code) ?? code
    } catch {
      return code
    }
  }
  const target = name(s.planLanguage)
  const source = name(s.sourceLanguage)
  const languages = source && source !== target ? `${source} → ${target}` : target
  const secs = Math.round(s.durationMs / 1000)
  const length = secs > 0 ? `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}` : ''
  return [LANE_NAMES[s.recipe], languages, length].filter(Boolean).join(' · ')
}

export function Bar({
  s,
  here,
  title,
  meta,
  locked = false,
  tools,
  next,
}: {
  s: Studio
  /** The screen this step is, in the task's steps. */
  here: Screen
  title: string
  meta: string
  /** Steps shut: no video yet, or one still being prepared. */
  locked?: boolean
  /** The step's own small tools, beside Saved: the editor's ⌘K, undo and redo. */
  tools?: ReactNode
  /** The button that moves it on; none where the step has its own (the form). */
  next?: ReactNode
}) {
  const { steps, now, finished, reached } = useSteps(s, here)
  const task = TASKS.find((t) => t.id === s.recipe)
  const saving = useIsMutating() > 0
  return (
    <div className="tk-bar">
      <button
        type="button"
        className="tk-back"
        aria-label="Back to Home"
        onClick={() => s.go('home')}
      >
        <IconBack />
      </button>
      <span className="tk-ico" aria-hidden="true">
        {task ? <task.icon /> : null}
      </span>
      <span className="tk-name">
        <b>{title}</b>
        <small>{meta}</small>
      </span>
      <nav className="tk-steps" aria-label="Steps">
        {steps.map(([label, screen], i) => {
          const done = !locked && (i < now || i <= finished)
          return (
            <span key={label} className="tk-step">
              {i ? <i aria-hidden="true" /> : null}
              <button
                type="button"
                className={i === now ? 'now' : done ? 'done' : undefined}
                aria-current={i === now ? 'step' : undefined}
                disabled={locked || i > reached || i === now}
                onClick={() => s.go(screen)}
              >
                <span>{done ? <IconCheck /> : i + 1}</span>
                {label}
              </button>
            </span>
          )
        })}
      </nav>
      {s.projectId ? (
        <span className="tk-saved" data-busy={saving || undefined} role="status">
          <i aria-hidden="true" />
          {saving ? 'Saving…' : 'Saved'}
        </span>
      ) : null}
      {tools ?? null}
      {next ?? null}
    </div>
  )
}

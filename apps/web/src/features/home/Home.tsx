/**
 * The Studio home: what to make, and what this week has been.
 *
 * From the top: a hello, the start bar that takes anything, the tasks one press each, this
 * week's work with the video to pick up beside it, and real episodes made with Lumina.
 */
import { useEffect } from 'react'

import { useSession, useTraining } from '../../api/queries'
import type { Studio } from '../../app/live'
import { Examples } from './Examples'
import { StartBar } from './StartBar'
import { SERIES_SOON, startTask, TASKS } from './tasks'
import { Week } from './Week'
import './home.css'

export function Home({ s }: { s: Studio }) {
  const session = useSession().data
  //: Their first name when they gave one, then the channel's; never the email address.
  const who = session?.display_name?.trim().split(/\s+/)[0] || s.channel?.name?.trim() || ''
  //: A tool named in the address (`#/home?task=dub`, the landing's "Dub" link): its form, once.
  useEffect(() => {
    const task = taskInAddress()
    if (!task) return
    try {
      window.history.replaceState(window.history.state, '', '#/home')
    } catch {
      /* a sandboxed frame can refuse */
    }
    startTask(s, task)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, as the page opens
  }, [])
  const news = useTraining().data?.news
  return (
    <div className="hm">
      {news ? (
        <button
          type="button"
          className="hm-news"
          onClick={() => {
            try {
              window.localStorage.setItem('lumina-voice-tool', 'create')
            } catch {
              //: Private windows: Voice opens on its own news anyway.
            }
            s.go('voice')
          }}
        >
          <i aria-hidden="true" />
          <b>{news === 'ready' ? 'Your voice is ready' : 'Training your voice stopped'}</b>
          <span>
            {news === 'ready'
              ? 'Hear its four versions and keep the one most like you.'
              : 'See why, and send it again.'}
          </span>
          <em>{news === 'ready' ? 'Hear them' : 'See why'}</em>
        </button>
      ) : null}
      <p className="hm-hello">{who ? `${greeting()}, ${who}` : greeting()}</p>
      <h1 className="hm-h1">What do you want to make?</h1>
      <StartBar s={s} />
      <div className="hm-tasks" role="list">
        {TASKS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="listitem"
            className="hm-task"
            aria-disabled={t.soon || undefined}
            title={t.soon ? SERIES_SOON : undefined}
            onClick={() => (t.soon ? undefined : startTask(s, t.id))}
          >
            <span className="hm-task-icon">
              <t.icon />
            </span>
            <b>
              {t.name}
              {t.soon ? <span className="ui-soon">Soon</span> : null}
            </b>
            <small>{t.line}</small>
          </button>
        ))}
      </div>
      <Week s={s} />
      <Examples />
    </div>
  )
}

/** The part of the day, as a person would say hello in it. */
function greeting(): string {
  const hour = new Date().getHours()
  return hour < 5
    ? 'Good evening'
    : hour < 12
      ? 'Good morning'
      : hour < 18
        ? 'Good afternoon'
        : 'Good evening'
}

/** A task named in the address, when it is one Home offers. */
export function taskInAddress(): string | null {
  const id = new URLSearchParams(window.location.hash.split('?')[1] ?? '').get('task')
  return id && TASKS.some((t) => t.id === id && !t.soon) ? id : null
}

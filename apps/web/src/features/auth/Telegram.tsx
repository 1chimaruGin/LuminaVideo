/**
 * "Continue in Telegram": open our bot, press Start, then Yes.
 *
 * Telegram has no page to send a browser to, so the bot asks instead: the link opens it with a
 * code, it asks "Sign in to Lumina?", and this panel asks the server every couple of seconds
 * whether Yes was pressed. On a computer the same link is a QR code for the phone's camera,
 * since that is where most people have Telegram.
 *
 * One panel for both uses: signing in (the sign-in card) and joining Telegram to the account
 * (Profile → Connected accounts).
 */
import { useEffect, useRef } from 'react'

import type { SessionOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import { useTelegramCheck, useTelegramStart } from '../../api/queries'
import { MarkTelegram } from '../../app/brand-icons'
import './telegram.css'

const SAID: Record<string, string> = {
  waiting: 'Waiting for you in Telegram…',
  asked: 'Now press “Yes” in Telegram.',
  denied: 'You pressed No in Telegram, so nothing happened.',
  expired: 'That link has expired.',
  elsewhere: 'That Telegram is already joined to a different Lumina account.',
}

export function TelegramWait({
  join,
  onDone,
  onCancel,
}: {
  /** Join Telegram to the signed-in account, rather than sign in with it. */
  join: boolean
  /** Yes was pressed: the session when signing in, null when joining. */
  onDone: (session: SessionOut | null) => void
  onCancel: () => void
}) {
  const start = useTelegramStart(join)
  const started = start.data
  const check = useTelegramCheck(started)
  const state = check.data?.state

  //: Once per panel. A ref, not an empty effect alone: development runs effects twice, and two
  //: links would leave the first one asking for nothing.
  const asked = useRef(false)
  useEffect(() => {
    if (asked.current) return
    asked.current = true
    start.mutate()
  }, [start])

  const finished = useRef(false)
  useEffect(() => {
    if (state !== 'done' || finished.current) return
    finished.current = true
    onDone(check.data?.session ?? null)
  }, [state, check.data, onDone])

  const again = () => {
    finished.current = false
    start.reset()
    start.mutate()
  }
  const over = state === 'denied' || state === 'expired' || state === 'elsewhere'
  const problem = start.error
    ? (messageOf(start.error) ?? 'Telegram could not be reached. Try again.')
    : check.error
      ? 'Lost touch with Lumina. Try again.'
      : null

  return (
    <div className="tg">
      <div className="tg-head">
        <MarkTelegram size={30} />
        <div>
          <b>{join ? 'Connect Telegram' : 'Continue with Telegram'}</b>
          <small>
            Open Telegram, press <em>Start</em>, then <em>Yes</em>.
          </small>
        </div>
      </div>

      {started && !over ? (
        <div className="tg-body">
          <a className="ui-go tg-open" href={started.url} target="_blank" rel="noreferrer">
            Open Telegram
          </a>
          <figure className="tg-qr">
            <img src={started.qr} alt="" width={132} height={132} />
            <figcaption>Or scan it with your phone’s camera.</figcaption>
          </figure>
        </div>
      ) : null}

      <p className="tg-state" role="status" data-bad={problem || over || undefined}>
        {problem ??
          (state === 'done'
            ? join
              ? 'Connected.'
              : 'Signed in.'
            : started
              ? SAID[state ?? 'waiting']
              : 'Getting your link…')}
      </p>

      <span className="tg-acts">
        {over || problem ? (
          <button type="button" className="ui-go tg-again" onClick={again}>
            Try again
          </button>
        ) : null}
        <button type="button" className="ui-chip" onClick={onCancel}>
          Cancel
        </button>
      </span>
    </div>
  )
}

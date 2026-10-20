/**
 * Credits.
 *
 * The brief's rule is that any button which spends credits says what it will spend. This is
 * the other half: what things cost, stated plainly, away from the moment of spending.
 */
import { useEffect, useRef, useState } from 'react'

import type { LedgerEntryOut, TariffOut } from '@lumina/client'

import { useHistory, useTariff } from '../../api/queries'
import { PACKS } from '../data'
import { View } from '../Shell'
import { LoadError } from '../Trouble'
import { IconBack, IconRefresh } from '../icons'

/** Where someone who wants credits before payments open can ask for them. */
const SUPPORT = 'support@lumina-video.app'

/** The price list, in the words a creator uses — from the server's own numbers. */
function prices(t: TariffOut): [string, string, boolean][] {
  return [
    [`First ${t.included_minutes} minutes of every video`, 'Included', true],
    ['Subtitle or dub: listening, per minute after that', `${t.listen_per_minute}`, false],
    ['Each extra subtitle language, per minute', `${t.translate_per_minute}`, false],
    ['Voice, per minute of speech · Basic', `${t.voice_per_minute}`, false],
    ['Voice, per minute of speech · Standard', `${t.voice_standard_per_minute}`, false],
    ['Voice, per minute of speech · Premium', `${t.voice_premium_per_minute}`, false],
    ['Export, per shape', `${t.export_minimum} + ${t.export_per_minute}/min`, false],
    ['Clip · finding the moments in a long video', `${t.find_moments}`, false],
    ['Narrate · writing and picturing the script', `${t.write_script}`, false],
    ['Recap · writing it across the video, per minute', `${t.recap_per_minute}`, false],
    ['Generate · a draft of the whole video', `${t.draft}`, false],
    ['Generate · finish one scene properly', `${t.scene_finish}`, false],
    ['Try a scene again', 'Free', true],
  ]
}

/**
 * What one ledger entry means, in words.
 *
 * The ledger is double-entry, so a refund and a commit both discharge a reserve and both
 * appear as their own row. Collapsing them into a net figure would hide the difference
 * between "this cost you 15" and "this failed and you got it back", which is exactly what
 * someone checking their balance after a bad run needs to see.
 */
/** What a charge was for, from the reason the server wrote on it. */
function spentOn(reason: string): string | null {
  if (reason === 'listen') return 'Listening to your video'
  if (reason === 'find moments') return 'Finding the moments'
  if (reason === 'write script') return 'Writing the narration'
  if (reason.startsWith('translate')) {
    const code = reason.split(' ')[1]
    return code ? `Translating into ${code.toUpperCase()}` : 'Translating'
  }
  return null
}

function describe(entry: LedgerEntryOut): { what: string; delta: number } {
  const reason = entry.reason ?? ''
  switch (entry.kind) {
    case 'grant':
      return {
        what: reason === 'welcome' ? 'Welcome credits' : 'Credits added',
        delta: entry.amount,
      }
    case 'reserve':
      //: Work charged as it happened says what it was; a hold for work still running does not.
      return { what: spentOn(reason) ?? 'Set aside for work', delta: -entry.amount }
    case 'refund':
      return {
        what: reason === 'policy_rejection' ? 'Refunded — request refused' : 'Refunded',
        delta: entry.amount,
      }
    default:
      return { what: 'Spent', delta: 0 }
  }
}

/** Relative, because "3 days ago" reads faster than a date and needs no locale. */
function when(iso: string): string {
  const ms = Date.now() - new Date(iso).getTime()
  const mins = Math.round(ms / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins}m ago`
  const hours = Math.round(mins / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.round(hours / 24)}d ago`
}

type Pack = (typeof PACKS)[number]

/**
 * How much cheaper a pack is than buying credits at one cent each.
 *
 * Worked out from the pack's own price rather than written beside it, so the saving cannot
 * drift from the price when one of them changes.
 */
function saving(p: Pack): number {
  const dollars = Number(p.price.replace(/[^0-9.]/g, ''))
  const face = p.credits / 100
  return dollars && face ? Math.round((1 - dollars / face) * 100) : 0
}

/**
 * What a pack buys, in minutes of the most common job: a dub with the Standard voice.
 *
 * Rounded down to tens and said as "about", because a minute's real cost depends on the video.
 */
function buys(p: Pack, t: TariffOut | undefined): string | null {
  if (!t) return null
  const perMinute = t.listen_per_minute + t.voice_standard_per_minute
  if (perMinute <= 0) return null
  const minutes = Math.floor(p.credits / perMinute / 10) * 10
  return `about ${minutes.toLocaleString()} dubbed minutes`
}

function sentence(text: string): string {
  return text ? text[0]!.toUpperCase() + text.slice(1) : text
}

/** How `buys` counted, for the tooltip — so "dubbed minutes" is not taken as a promise. */
const BUYS_HOW = 'Listening plus the Standard voice, per minute. Longer exports cost a little more.'

/**
 * The ways to pay once payments open.
 *
 * Offered so the choice is visible ahead of time, but nothing here takes a payment: there is
 * no provider yet, so the card panel has no card fields and the wallets show no code. A form
 * that accepted a card number and went nowhere would be worse than no form at all.
 */
const METHODS = [
  {
    id: 'card',
    name: 'Card',
    line: 'Visa, Mastercard',
    how: 'You will enter your card with the payment provider. Lumina never sees the number.',
  },
  {
    id: 'kbzpay',
    name: 'KBZPay',
    line: 'Scan a code · Myanmar',
    how: 'A code appears here; scan it in KBZPay and confirm. Credits arrive when it clears.',
  },
  {
    id: 'wavepay',
    name: 'WavePay',
    line: 'Scan a code · Myanmar',
    how: 'A code appears here; scan it in WavePay and confirm. Credits arrive when it clears.',
  },
] as const

export function Credits({
  balance,
  onBuy,
}: {
  /** Null when it has not arrived: a dash, not a 0 that says the credits are gone. */
  balance: number | null
  /** Re-reads the balance. Credits added by support arrive without any action here. */
  onBuy: (n: number) => void
}) {
  const history = useHistory()
  const tariff = useTariff()
  //: The checkout is a section of this screen rather than a route: there is nothing to come
  //: back to by link while payments are closed, and Back on the section returns to the list.
  const [checkout, setCheckout] = useState<number | null>(null)
  const top = useRef<HTMLDivElement>(null)

  // Each switch starts at the top of the page, not halfway down where the last one was left.
  useEffect(() => {
    top.current?.scrollIntoView({ block: 'start' })
  }, [checkout])

  if (checkout !== null) {
    return (
      <View>
        <div ref={top} />
        <Checkout
          balance={balance}
          tariff={tariff.data}
          initial={checkout}
          onBack={() => setCheckout(null)}
          onRefresh={() => {
            onBuy(0)
            void history.refetch()
          }}
        />
      </View>
    )
  }

  const best = PACKS.find((p) => p.best) ?? PACKS[0]!

  return (
    <View>
      <div ref={top} />
      <div className="cr">
        <section className="cr-main" aria-label="Balance">
          <div className="cr-balance">
            <span className="cr-label">Your balance</span>
            <div className="cr-amount">
              <span className="cr-num">{balance === null ? '—' : balance.toLocaleString()}</span>
              <span>credits</span>
            </div>
            {/* No promise the server does not keep: there is no monthly grant, so nothing
                "arrives". A refund is real — it is its own row in the ledger below. */}
            <p className="cr-small">
              One credit is one US cent. No subscription — credits are spent only on the steps you
              choose, and a step that fails gives them back.
            </p>
          </div>

          <div className="cr-block">
            <div className="cr-head">
              <h2>Top up</h2>
              <button className="btn primary sm" onClick={() => setCheckout(best.credits)}>
                Add credits
              </button>
            </div>
            <div className="cr-packs">
              {PACKS.map((p) => {
                const off = saving(p)
                return (
                  <button
                    key={p.credits}
                    type="button"
                    className={`card cr-pack${p.best ? ' best' : ''}`}
                    onClick={() => setCheckout(p.credits)}
                    aria-label={`${p.credits.toLocaleString()} credits for ${p.price}`}
                  >
                    <span className="cr-pack-num">{p.credits.toLocaleString()}</span>
                    <span className="cr-small">
                      {p.price}
                      {off > 0 ? (
                        <span className={`cr-off${p.best ? ' cr-gold' : ''}`}>
                          <span className="cr-sep"> · </span>save {off}%
                        </span>
                      ) : null}
                    </span>
                  </button>
                )
              })}
            </div>
            {/* Said before anyone presses anything, so the checkout's closed button is not a
                surprise. A tile that silently does nothing makes people press it twice and
                then doubt the balance. */}
            <p className="cr-small">
              Card, KBZPay or WavePay. Payments open soon — until then,{' '}
              <a href={`mailto:${SUPPORT}?subject=Credits`}>write to {SUPPORT}</a> for credits.
            </p>
          </div>

          <div className="cr-block">
            <h2>Recent</h2>
            <div className="card cr-list">
              {/* A commit only confirms a hold already listed; it moves no credits, so a row
                  for it would read "Spent 0". */}
              {(history.data ?? [])
                .filter((entry) => entry.kind !== 'commit')
                .slice(0, 12)
                .map((entry) => {
                  const { what, delta } = describe(entry)
                  return (
                    <div className="cr-row" key={entry.id}>
                      <span className="cr-what">
                        {what}
                        <span className="cr-when">{when(entry.created_at)}</span>
                      </span>
                      <span className={`cr-delta${delta > 0 ? ' up' : ''}`}>
                        {delta > 0 ? `+${delta}` : delta < 0 ? `−${-delta}` : '0'}
                      </span>
                    </div>
                  )
                })}
              {history.isError && !history.data ? (
                <LoadError
                  compact
                  error={history.error}
                  onRetry={() => history.refetch()}
                  what="Your recent credits could not be loaded."
                />
              ) : null}
              {history.isLoading ? <p className="cr-row cr-muted">Loading…</p> : null}
              {/* "Nothing spent yet" only when the list actually came back empty. */}
              {history.isSuccess && !history.data.length ? (
                <p className="cr-row cr-muted">Nothing spent yet.</p>
              ) : null}
            </div>
          </div>
        </section>

        <section className="card cr-tariff" aria-label="What things cost">
          <div className="cr-row cr-tariff-head">
            <h2>What things cost</h2>
            <span className="cr-label">credits</span>
          </div>
          {/* Not an empty card: a price list that did not load says so. */}
          {tariff.isError && !tariff.data ? (
            <LoadError
              compact
              error={tariff.error}
              onRetry={() => tariff.refetch()}
              what="The price list could not be loaded."
            />
          ) : null}
          {tariff.isLoading ? <p className="cr-row cr-muted">Loading…</p> : null}
          {(tariff.data ? prices(tariff.data) : []).map(([what, cost, good]) => (
            <div className="cr-row" key={what}>
              <span className="cr-what">{what}</span>
              {good ? (
                <span className="tag good">{cost}</span>
              ) : (
                <span className="cr-cost">{cost}</span>
              )}
            </div>
          ))}
        </section>
      </div>
    </View>
  )
}

/**
 * Add credits: pick a pack, pick a way to pay, see the total.
 *
 * Everything up to the pay button is real arithmetic on the real balance. The pay button
 * itself is closed, and says why, because there is no payment provider behind it yet; it must
 * never look as if a payment went through.
 */
function Checkout({
  balance,
  tariff,
  initial,
  onBack,
  onRefresh,
}: {
  balance: number | null
  tariff: TariffOut | undefined
  initial: number
  onBack: () => void
  onRefresh: () => void
}) {
  const [credits, setCredits] = useState(initial)
  const [method, setMethod] = useState<(typeof METHODS)[number]['id']>('card')
  const pack = PACKS.find((p) => p.credits === credits) ?? PACKS[0]!
  const way = METHODS.find((m) => m.id === method) ?? METHODS[0]

  // Escape steps back to the list, the way it closes a sheet everywhere else.
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onBack()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onBack])

  return (
    <div className="cr co">
      <section className="cr-main">
        <div className="cr-balance">
          <button className="btn quiet sm co-back" onClick={onBack}>
            <IconBack size={16} />
            Credits
          </button>
          <h1 className="co-title">Add credits</h1>
          <p className="co-lede">
            One credit is one US cent. Anything held for a step that fails comes back to you.
          </p>
        </div>

        <div className="co-packs" role="radiogroup" aria-label="Pack">
          {PACKS.map((p) => {
            const off = saving(p)
            const gets = buys(p, tariff)
            return (
              <button
                key={p.credits}
                type="button"
                role="radio"
                aria-checked={p.credits === credits}
                className="card co-pick co-pack"
                onClick={() => setCredits(p.credits)}
              >
                {p.best ? <span className="co-best">Best value</span> : null}
                <span className="co-pack-num">{p.credits.toLocaleString()}</span>
                <span className="cr-label co-unit">credits</span>
                <span className="co-price">{p.price}</span>
                <span className="cr-small co-gets" title={gets ? BUYS_HOW : undefined}>
                  {sentence([off > 0 ? `${off}% off` : null, gets].filter(Boolean).join(' · '))}
                </span>
              </button>
            )
          })}
        </div>

        <div className="cr-block">
          <span className="cr-label">Pay with</span>
          <div className="co-ways" role="radiogroup" aria-label="Payment method">
            {METHODS.map((m) => (
              <button
                key={m.id}
                type="button"
                role="radio"
                aria-checked={m.id === method}
                aria-label={m.name}
                className="card co-pick co-way"
                onClick={() => setMethod(m.id)}
              >
                <b>{m.name}</b>
                <span className="cr-small">{m.line}</span>
              </button>
            ))}
          </div>
          <div className="card co-how">
            <span className="tag">Not connected yet</span>
            <p className="cr-small">{way.how}</p>
          </div>
        </div>
      </section>

      <aside className="card co-sum" aria-label="Summary">
        <h2>Summary</h2>
        <div className="co-line">
          <span>{pack.credits.toLocaleString()} credits</span>
          <span className="co-mono">{pack.price}</span>
        </div>
        <div className="co-line">
          <span>Your balance after</span>
          <span className="co-mono cr-gold">
            {balance === null ? '—' : (balance + pack.credits).toLocaleString()}
          </span>
        </div>
        <div className="co-line">
          <span>Paying with</span>
          <span>{way.name}</span>
        </div>
        <hr />
        <div className="co-line co-total">
          <b>Total</b>
          <span>{pack.price}</span>
        </div>
        <button
          type="button"
          className="btn primary co-pay"
          disabled
          aria-describedby="co-closed"
          title="Payments are not connected yet"
        >
          Pay {pack.price}
        </button>
        <p id="co-closed" className="co-note">
          Payments open soon — write to{' '}
          <a href={`mailto:${SUPPORT}?subject=Credits: ${pack.credits.toLocaleString()}`}>
            {SUPPORT}
          </a>{' '}
          for credits today.
        </p>
        {/* Credits added by hand land in the ledger; this reads the balance again without a
            reload, for someone who has just heard back from support. */}
        <button type="button" className="btn quiet sm co-refresh" onClick={onRefresh}>
          <IconRefresh size={14} />
          Check my balance again
        </button>
      </aside>
    </div>
  )
}

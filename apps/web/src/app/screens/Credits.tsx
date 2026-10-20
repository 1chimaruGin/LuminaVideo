/**
 * Credits.
 *
 * The brief's rule is that any button which spends credits says what it will spend. This is
 * the other half: what things cost, stated plainly, away from the moment of spending.
 */
import type { LedgerEntryOut, TariffOut } from '@lumina/client'

import { useHistory, useTariff } from '../../api/queries'
import { PACKS } from '../data'
import { Head, View } from '../Shell'
import { LoadError } from '../Trouble'

/** The price list, in the words a creator uses — from the server's own numbers. */
function prices(t: TariffOut): [string, string, boolean][] {
  return [
    [`First ${t.included_minutes} minutes of every video`, 'Included', true],
    ['Subtitle or dub: listening, per minute after that', `${t.listen_per_minute}`, false],
    ['Each extra subtitle language, per minute', `${t.translate_per_minute}`, false],
    ['Voice, per minute of speech: Basic', `${t.voice_per_minute}`, false],
    ['Voice, per minute of speech: Standard', `${t.voice_standard_per_minute}`, false],
    ['Voice, per minute of speech: Premium', `${t.voice_premium_per_minute}`, false],
    ['Export, per shape', `${t.export_minimum} + ${t.export_per_minute}/min`, false],
    ['Clip: finding the moments in a long video', `${t.find_moments}`, false],
    ['Narrate: writing and picturing the script', `${t.write_script}`, false],
    ['Recap: writing it across the video, per minute', `${t.recap_per_minute}`, false],
    ['Recap: watching the whole video, per minute extra', `${t.recap_watch_per_minute}`, false],
    ['Generate: a draft of the whole video', `${t.draft}`, false],
    ['Generate: finish one scene properly', `${t.scene_finish}`, false],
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
      return { what: reason === 'welcome' ? 'Welcome credits' : 'Credits added', delta: entry.amount }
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

export function Credits({
  balance,
  onBuy,
}: {
  /** Null when it has not arrived: a dash, not a 0 that says the credits are gone. */
  balance: number | null
  onBuy: (n: number) => void
}) {
  const history = useHistory()
  const tariff = useTariff()

  return (
    <View mid>
      <Head
        kicker="Credits"
        title={balance === null ? '—' : String(balance)}
        //: No promise the server does not keep: there is no monthly grant, so nothing "arrives".
        lede="One credit is one cent. No subscription — credits are spent only on the steps you choose."
      />

      <div className="stack">
        <section>
          <div className="label">Top up</div>

          {/* Disabled, and saying so. Payments are the Platform plane's job and Stripe is not
              wired; a tile that silently does nothing is worse than one that is visibly not
              ready, because the user presses it twice and then doubts the balance. */}
          <p className="hint" style={{ margin: '0 0 10px' }}>
            Card payments are not connected yet.
          </p>
          <div className="tiles">
            {PACKS.map((p) => (
              <button
                key={p.credits.toLocaleString()}
                className="tile"
                disabled
                title="Card payments are not connected yet"
                onClick={() => onBuy(p.credits)}
                style={
                  p.best
                    ? {
                        borderColor: 'rgba(110,231,168,.4)',
                        background:
                          'linear-gradient(150deg, rgba(110,231,168,.08), var(--panel) 70%)',
                      }
                    : undefined
                }
              >
                <span style={{ font: '600 26px/1 var(--display)' }}>
                  {p.credits.toLocaleString()}
                </span>
                <em style={{ marginTop: 8 }}>
                  {p.price}
                  {p.best ? ' · best value' : ''}
                </em>
              </button>
            ))}
          </div>
        </section>

        <section>
          <div className="label">What things cost</div>
          <div className="card">
            {/* Not an empty card: a price list that did not load says so. */}
            {tariff.isError && !tariff.data ? (
              <LoadError
                compact
                error={tariff.error}
                onRetry={() => tariff.refetch()}
                what="The price list could not be loaded."
              />
            ) : null}
            {(tariff.data ? prices(tariff.data) : []).map(([what, cost, good]) => (
              <div className="rowline" key={what}>
                <span>{what}</span>
                <span className={`tag ${good ? 'good' : ''}`}>
                  {cost === 'Free' || cost === 'Included' ? cost : `${cost} CR`}
                </span>
              </div>
            ))}
          </div>
        </section>

        <section>
          <div className="label">Recent</div>
          <div className="card">
            {(history.data ?? []).slice(0, 12).map((entry) => {
              const { what, delta } = describe(entry)
              return (
                <div className="rowline" key={entry.id}>
                  <span>
                    {what}
                    <span className="muted" style={{ marginInlineStart: 10, fontSize: 13 }}>
                      {when(entry.created_at)}
                    </span>
                  </span>
                  <span
                    style={{
                      font: '600 14px/1 var(--mono)',
                      color: delta > 0 ? 'var(--good)' : 'var(--ink-2)',
                    }}
                  >
                    {delta > 0 ? `+${delta}` : delta}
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
            {/* "Nothing spent yet" only when the list actually came back empty. */}
            {history.isSuccess && !history.data.length ? (
              <div className="rowline">
                <span className="muted">Nothing spent yet.</span>
              </div>
            ) : null}
          </div>
        </section>
      </div>
    </View>
  )
}

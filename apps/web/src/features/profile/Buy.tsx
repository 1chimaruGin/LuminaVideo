/**
 * Buying credits, by hand (#35; redesigned 29 Nov 2026): three packs, priced in kyat in Myanmar
 * and in US dollars elsewhere; "Buy" opens a sheet at the side where the way to pay is chosen —
 * KBZPay (its QR and number shown only then), USDT or USDC, card later — and the receipt is
 * sent. The team checks it in Telegram; the credits arrive when it is confirmed, and a payment
 * waiting or rejected shows at the top of History until then.
 */
import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { encode } from 'uqr'

import type { PackOut, PacksOut, PaymentOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import { usePacks, usePay } from '../../api/queries'
import { uploadFile } from '../../api/upload'
import { IconClose, IconUpload } from '../../ui/icons'

/** The server's support address (`lumina.api.failures.SUPPORT`). */
const SUPPORT = 'support@lumina-video.app'
const CURRENCY_KEY = 'lumina.pay.currency'

type Currency = 'ks' | 'usd'
type Method = 'kbzpay' | 'crypto'

export const ks = (n: number) => `${n.toLocaleString('en')} Ks`
export const usd = (cents: number) =>
  cents % 100 ? `$${(cents / 100).toFixed(2)}` : `$${(cents / 100).toLocaleString('en')}`
const priceOf = (p: PackOut, c: Currency) => (c === 'ks' ? ks(p.kyat) : usd(p.usd_cents))

/** What a payment paid, as its row says it: "45,000 Ks", "USDT · $10". */
export function paidOf(p: PaymentOut): string {
  return p.method === 'crypto'
    ? `${p.coin ?? 'Crypto'} · ${usd(p.usd_cents ?? 0)}`
    : ks(p.kyat ?? 0)
}

/** Kyat for someone in Myanmar (by their clock or their language), dollars for everyone else;
 *  changed by hand, remembered. */
function firstCurrency(): Currency {
  try {
    const kept = localStorage.getItem(CURRENCY_KEY)
    if (kept === 'ks' || kept === 'usd') return kept
  } catch {
    // Not remembered: guessed again.
  }
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (zone === 'Asia/Yangon' || zone === 'Asia/Rangoon') return 'ks'
  } catch {
    // No time zone to go by.
  }
  const langs = navigator.languages?.length ? navigator.languages : [navigator.language]
  return langs.some((l) => l?.toLowerCase().startsWith('my')) ? 'ks' : 'usd'
}

export function Buy() {
  const packs = usePacks()
  const [currency, setCurrency] = useState<Currency>(firstCurrency)
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => {
    try {
      localStorage.setItem(CURRENCY_KEY, currency)
    } catch {
      // Not remembered: guessed next time.
    }
  }, [currency])
  const data = packs.data
  if (!data) return null
  const list = data.packs
  const canPay = Boolean(data.kbzpay) || (data.crypto ?? []).length > 0
  if (!canPay || !list.length)
    return (
      <div className="pf-buy">
        <span>
          <b>
            Buy credits <span className="ui-soon">Soon</span>
          </b>
          <small>
            Payments open soon. Need credits now? Write to{' '}
            <a href={`mailto:${SUPPORT}`}>{SUPPORT}</a>.
          </small>
        </span>
      </div>
    )
  //: What the smallest pack would cost for as many credits: the saving a bigger one shows.
  const first = list[0]!
  const saving = (p: PackOut) => {
    const each = currency === 'ks' ? first.kyat / first.credits : first.usd_cents / first.credits
    const paid = currency === 'ks' ? p.kyat : p.usd_cents
    const saved = Math.round(p.credits * each - paid)
    return saved > 0 ? `Save ${currency === 'ks' ? ks(saved) : usd(saved)}` : null
  }
  return (
    <section className="pf-pay" aria-label="Buy credits">
      <div className="pf-pay-head">
        <h3 className="pf-sub3">Buy credits</h3>
        <div className="pf-cur" role="radiogroup" aria-label="Prices in">
          {(
            [
              ['ks', 'Kyat'],
              ['usd', 'US$'],
            ] as [Currency, string][]
          ).map(([c, label]) => (
            <button
              key={c}
              type="button"
              role="radio"
              aria-checked={currency === c}
              onClick={() => setCurrency(c)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="pf-packs">
        {list.map((p) => (
          <button key={p.id} type="button" onClick={() => setOpen(p.id)}>
            <b>{p.credits.toLocaleString('en')} credits</b>
            <span>{priceOf(p, currency)}</span>
            <small>{saving(p) ?? 'Starter'}</small>
            <i className="pf-buy-go">Buy</i>
          </button>
        ))}
      </div>
      {open ? (
        <Sheet
          data={data}
          pack={open}
          currency={currency}
          onPack={setOpen}
          onClose={() => setOpen(null)}
        />
      ) : null}
    </section>
  )
}

/**
 * The sheet a pack is bought in: the pack (changed here too), how to pay, where to pay, and the
 * receipt. Sent, it says what happens next.
 */
function Sheet({
  data,
  pack,
  currency,
  onPack,
  onClose,
}: {
  data: PacksOut
  pack: string
  currency: Currency
  onPack: (id: string) => void
  onClose: () => void
}) {
  const pay = usePay()
  const kbz = data.kbzpay
  const wallets = data.crypto ?? []
  const chosen = data.packs.find((p) => p.id === pack) ?? data.packs[0]!
  const [method, setMethod] = useState<Method | null>(
    currency === 'ks' && kbz ? 'kbzpay' : wallets.length ? 'crypto' : kbz ? 'kbzpay' : null,
  )
  const [wallet, setWallet] = useState(wallets[0]?.id ?? null)
  const [txid, setTxid] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [sending, setSending] = useState(false)
  const [failed, setFailed] = useState<unknown>(null)
  const [sent, setSent] = useState<PaymentOut | null>(null)
  const w = wallets.find((x) => x.id === wallet) ?? wallets[0]
  //: One network for every coin (BNB Chain for USDT and USDC): the choice is only the coin.
  const oneNetwork = new Set(wallets.map((x) => x.network)).size === 1
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [onClose])

  const send = async () => {
    if (!file || !method || sending) return
    setSending(true)
    setFailed(null)
    try {
      const up = await uploadFile(file)
      const made = await pay.mutateAsync({
        pack: chosen.id as 'small',
        receipt_asset_id: up.asset_id,
        method,
        wallet: method === 'crypto' ? (w?.id ?? null) : null,
        txid: method === 'crypto' && txid.trim() ? txid.trim() : null,
      })
      setSent(made)
    } catch (e) {
      setFailed(e)
    } finally {
      setSending(false)
    }
  }
  return createPortal(
    <div className="lv">
      <div className="pf-veil" onClick={onClose} />
      <aside className="pf-sheet" role="dialog" aria-modal="true" aria-label="Buy credits">
        <header>
          <b>Buy credits</b>
          <button type="button" className="ui-round" aria-label="Close" onClick={onClose}>
            <IconClose />
          </button>
        </header>

        {sent ? (
          <div className="pf-sheet-body pf-done">
            <span className="pf-done-mark" aria-hidden="true">
              ✓
            </span>
            <b>Sent for checking</b>
            <p>
              Payment {sent.code} · {sent.credits.toLocaleString('en')} credits · {paidOf(sent)}.
              The team checks it, usually within a day, and your credits arrive then. Until then it
              waits at the top of History.
            </p>
            <button type="button" className="ui-go" onClick={onClose}>
              Done
            </button>
          </div>
        ) : (
          <>
            <div className="pf-sheet-body">
              <div className="pf-blk">
                <span className="pf-lbl">Credits</span>
                <div className="pf-seg" role="radiogroup" aria-label="Credits">
                  {data.packs.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      role="radio"
                      aria-checked={p.id === chosen.id}
                      onClick={() => onPack(p.id)}
                    >
                      {p.credits.toLocaleString('en')}
                    </button>
                  ))}
                </div>
              </div>

              <div className="pf-blk">
                <span className="pf-lbl">Pay with</span>
                <div className="pf-methods" role="radiogroup" aria-label="Pay with">
                  <MethodCard
                    on={method === 'kbzpay'}
                    off={!kbz}
                    name="KBZPay"
                    line="In Myanmar, in kyat"
                    onPick={() => setMethod('kbzpay')}
                  />
                  <MethodCard
                    on={method === 'crypto'}
                    off={!wallets.length}
                    name="USDT or USDC"
                    line="Anywhere, in US dollars"
                    onPick={() => setMethod('crypto')}
                  />
                  <MethodCard off name="Card" line="Visa, Mastercard" onPick={() => {}} />
                </div>
              </div>

              {method === 'kbzpay' && kbz ? (
                <ol className="pf-steps">
                  <li>
                    <b>Pay {ks(chosen.kyat)} with KBZPay</b>
                    <small>Scan the QR in KBZPay, or pay this number. Pay the exact amount.</small>
                    <div className="pf-kbz-card">
                      <img src={kbz.qr_url} alt="KBZPay QR to pay Lumina" />
                      <span className="pf-kbz">
                        <span>
                          <small>Phone</small>
                          <b>{kbz.phone}</b>
                        </span>
                        <span>
                          <small>Name</small>
                          <b>{kbz.name}</b>
                        </span>
                        <Copy text={kbz.phone} label="Copy number" />
                      </span>
                    </div>
                  </li>
                  <li>
                    <b>Send the receipt</b>
                    <small>A screenshot of the payment in KBZPay.</small>
                    <ReceiptPick
                      file={file}
                      onFile={setFile}
                      disabled={sending}
                      what="KBZPay"
                      noun="receipt"
                    />
                  </li>
                </ol>
              ) : null}

              {method === 'crypto' && w ? (
                <ol className="pf-steps">
                  <li>
                    <b>
                      Send {chosen.usd_cents / 100} {w.coin}
                    </b>
                    <small>Scan the QR in your wallet, or copy the address.</small>
                    {wallets.length > 1 ? (
                      <div className="pf-seg pf-seg-sm" role="radiogroup" aria-label="Coin">
                        {wallets.map((x) => (
                          <button
                            key={x.id}
                            type="button"
                            role="radio"
                            aria-checked={x.id === w.id}
                            onClick={() => setWallet(x.id)}
                          >
                            {oneNetwork ? x.coin : `${x.coin} · ${x.network}`}
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <div className="pf-kbz-card">
                      <AddressQr
                        text={w.address}
                        label={`QR of the ${w.coin} address on ${w.network}`}
                      />
                      <div className="pf-addr">
                        <small>
                          To this {w.coin} address on {w.network}
                        </small>
                        <code>{w.address}</code>
                        <Copy text={w.address} label="Copy address" />
                      </div>
                    </div>
                    <small className="pf-warn">
                      Only on {w.network}: sent on another network, it is lost. Fees are yours —{' '}
                      {chosen.usd_cents / 100} {w.coin} must arrive.
                    </small>
                  </li>
                  <li>
                    <b>Send the proof</b>
                    <small>The transaction ID, if your wallet shows it, and a screenshot.</small>
                    <input
                      className="pf-in pf-tx"
                      value={txid}
                      maxLength={120}
                      spellCheck={false}
                      placeholder="Transaction ID (optional)"
                      aria-label="Transaction ID"
                      onChange={(e) => setTxid(e.target.value.replace(/\s/g, ''))}
                    />
                    <ReceiptPick
                      file={file}
                      onFile={setFile}
                      disabled={sending}
                      what="wallet"
                      noun="screenshot"
                    />
                  </li>
                </ol>
              ) : null}
            </div>

            <footer className="pf-sheet-foot">
              {failed ? (
                <small className="pf-note pf-bad" role="alert">
                  {messageOf(failed) ?? 'That did not send. Try again.'}
                </small>
              ) : null}
              <button
                type="button"
                className="ui-go"
                disabled={!file || !method || sending}
                onClick={() => void send()}
              >
                {sending ? 'Sending…' : 'Send for checking'}
              </button>
              <small className="pf-mute">
                {file
                  ? 'The team checks it and adds your credits.'
                  : method === 'crypto'
                    ? 'Add the screenshot first.'
                    : 'Add the receipt first.'}
              </small>
            </footer>
          </>
        )}
      </aside>
    </div>,
    document.body,
  )
}

function MethodCard({
  on = false,
  off = false,
  name,
  line,
  onPick,
}: {
  on?: boolean
  off?: boolean
  name: string
  line: string
  onPick: () => void
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={on}
      aria-disabled={off || undefined}
      disabled={off}
      onClick={onPick}
    >
      <b>
        {name}
        {off ? <span className="ui-soon">Soon</span> : null}
      </b>
      <small>{line}</small>
    </button>
  )
}

function Copy({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false)
  return (
    <button
      type="button"
      className="ui-chip pf-sm"
      onClick={() =>
        void navigator.clipboard
          ?.writeText(text)
          .then(() => setDone(true))
          .catch(() => {})
      }
    >
      {done ? 'Copied' : label}
    </button>
  )
}

/**
 * A wallet address as a QR, made here from the address itself rather than kept as a picture:
 * it is always sharp, and it can never point somewhere the address beside it does not. Only
 * the bare address goes in, no network, as the wallets' own QRs do.
 */
function AddressQr({ text, label }: { text: string; label: string }) {
  const d = useMemo(() => {
    const { data } = encode(text, { ecc: 'M', border: 2 })
    let path = ''
    data.forEach((row, y) =>
      row.forEach((dark, x) => {
        if (dark) path += `M${x} ${y}h1v1h-1z`
      }),
    )
    return { path, size: data.length }
  }, [text])
  return (
    <svg
      className="pf-qr"
      viewBox={`0 0 ${d.size} ${d.size}`}
      shapeRendering="crispEdges"
      role="img"
      aria-label={label}
    >
      <rect width={d.size} height={d.size} fill="#fff" />
      <path d={d.path} fill="#000" />
    </svg>
  )
}

/**
 * The receipt's screenshot: a large box to press (or drop the picture on) until one is chosen,
 * then the picture itself, with Change and Remove.
 */
function ReceiptPick({
  file,
  onFile,
  disabled,
  what,
  noun,
}: {
  file: File | null
  onFile: (f: File | null) => void
  disabled: boolean
  /** Where the screenshot is from, for the box's words. */
  what: string
  /** What the picture is called: a KBZPay receipt, or a wallet's screenshot. */
  noun: 'receipt' | 'screenshot'
}) {
  const [over, setOver] = useState(false)
  const [preview, setPreview] = useState<string | null>(null)
  useEffect(() => {
    if (!file) return setPreview(null)
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  const take = (f: File | undefined | null) => {
    if (f && f.type.startsWith('image/')) onFile(f)
  }
  const input = (
    <input
      type="file"
      accept="image/*"
      disabled={disabled}
      onChange={(e) => {
        take(e.target.files?.[0])
        e.target.value = ''
      }}
    />
  )
  if (file)
    return (
      <div className="pf-picked">
        {preview ? <img src={preview} alt={`Your ${noun}`} /> : <span className="pf-thumb" />}
        <span className="pf-picked-name">
          <b>{file.name}</b>
          <small>{noun === 'receipt' ? 'Receipt' : 'Screenshot'} ready to send</small>
        </span>
        <span className="pf-acts">
          <label className="ui-chip pf-sm pf-change">
            {input}
            Change
          </label>
          <button
            type="button"
            className="ui-chip pf-sm"
            disabled={disabled}
            onClick={() => onFile(null)}
          >
            Remove
          </button>
        </span>
      </div>
    )
  return (
    <label
      className="pf-drop"
      data-over={over || undefined}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        take(e.dataTransfer.files?.[0])
      }}
    >
      {input}
      <span className="pf-drop-ico" aria-hidden="true">
        <IconUpload />
      </span>
      <span>
        <b>Upload {noun}</b>
        <small>Choose the {what} screenshot, or drop it here</small>
      </span>
    </label>
  )
}

/** Payments not yet in History's credits: waiting for the team, or rejected (with why). */
export function Waiting({ payments }: { payments: PaymentOut[] }) {
  //: A rejection stays a week; a confirmed one is a grant in History already.
  const weekAgo = Date.now() - 7 * 864e5
  const shown = payments.filter(
    (p) =>
      p.state === 'waiting' ||
      (p.state === 'rejected' && new Date(p.decided_at ?? p.created_at).getTime() > weekAgo),
  )
  if (!shown.length) return null
  return (
    <div className="pf-hist pf-paid">
      {shown.map((p) => (
        <div className="pf-h pf-h-2" key={p.id}>
          <span className="pf-what">
            <span>
              {p.credits.toLocaleString('en')} credits · {paidOf(p)}
            </span>
            <small>
              {p.state === 'rejected' && p.reason
                ? p.reason
                : `Sent ${new Date(p.created_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })} · payment ${p.code}`}
            </small>
          </span>
          <b className={`pf-state pf-state-${p.state}`}>
            {p.state === 'waiting' ? 'Being checked' : 'Rejected'}
          </b>
        </div>
      ))}
    </div>
  )
}

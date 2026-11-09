/**
 * Made with Lumina: real episodes, each moving on its own, silently, while it is on screen (the
 * user, 10 Nov 2026: "auto move better"), and "Make one like this" under each whose format is
 * built (`LikeSheet`). The still is a 20-50 KB picture with a 200-byte blurred copy drawn before
 * it; the clip is not asked for until the row is in view, and never on a light connection or for
 * a creator who asked for less motion (`Clip`).
 */
import { useEffect, useRef, useState } from 'react'

import { Clip } from '../../ui/Img'
import { EXAMPLES } from './examples'
import { MakeLike } from './LikeSheet'

export function Examples() {
  const [seen, setSeen] = useState<ReadonlySet<string>>(() => new Set())
  const row = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = row.current
    if (!el || typeof IntersectionObserver === 'undefined') return
    const watch = new IntersectionObserver(
      (items) =>
        setSeen((was) => {
          const now = new Set(was)
          for (const it of items) {
            const id = (it.target as HTMLElement).dataset.id!
            if (it.isIntersecting) now.add(id)
            else now.delete(id)
          }
          return now
        }),
      { threshold: 0.4 },
    )
    for (const card of el.querySelectorAll<HTMLElement>('[data-id]')) watch.observe(card)
    return () => watch.disconnect()
  }, [])
  return (
    <section className="hm-made" aria-label="Made with Lumina">
      <div className="hm-made-head">
        <h2>Made with Lumina</h2>
        <span>Your topic, told the same way</span>
      </div>
      <div className="hm-made-row" ref={row}>
        {EXAMPLES.map((x) => (
          <div key={x.id} className="hm-made-item">
            <div className="hm-made-card" data-id={x.id}>
              <Clip
                className="hm-made-clip"
                poster={`/examples/${x.id}.webp`}
                src={`/examples/${x.id}.mp4?v=2`}
                blur={x.blur}
                tint="#111"
                playing={seen.has(x.id)}
              />
              <b>
                {x.title}
                <small>{x.style}</small>
              </b>
            </div>
            <MakeLike example={x} className="hm-made-like" />
          </div>
        ))}
      </div>
    </section>
  )
}

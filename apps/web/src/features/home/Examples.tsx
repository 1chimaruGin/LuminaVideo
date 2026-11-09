/**
 * Made with Lumina: real episodes, each a still until it is pointed at or tapped, then a clip,
 * and "Make one like this" under each whose format is built (`LikeSheet`).
 * The still is a 20 KB picture with a 200-byte blurred copy drawn before it; the clip is not
 * asked for until it is wanted.
 */
import { useState } from 'react'

import { Clip } from '../../ui/Img'
import { EXAMPLES } from './examples'
import { MakeLike } from './LikeSheet'

export function Examples() {
  const [playing, setPlaying] = useState<string | null>(null)
  return (
    <section className="hm-made" aria-label="Made with Lumina">
      <div className="hm-made-head">
        <h2>Made with Lumina</h2>
        <span>Your topic, told the same way</span>
      </div>
      <div className="hm-made-row">
        {EXAMPLES.map((x) => (
          <div key={x.id} className="hm-made-item">
            <button
              type="button"
              className="hm-made-card"
              aria-pressed={playing === x.id}
              onPointerEnter={(e) => e.pointerType === 'mouse' && setPlaying(x.id)}
              onPointerLeave={(e) => e.pointerType === 'mouse' && setPlaying(null)}
              //: A tap or a key plays and stops it; a mouse already did, by pointing.
              onClick={(e) =>
                (e.nativeEvent as PointerEvent).pointerType !== 'mouse' &&
                setPlaying((p) => (p === x.id ? null : x.id))
              }
            >
              <Clip
                className="hm-made-clip"
                poster={`/examples/${x.id}.webp`}
                src={`/examples/${x.id}.mp4?v=2`}
                blur={x.blur}
                tint="#111"
                playing={playing === x.id}
              />
              <b>
                {x.title}
                <small>{x.style}</small>
              </b>
            </button>
            <MakeLike example={x} className="hm-made-like" />
          </div>
        ))}
      </div>
    </section>
  )
}

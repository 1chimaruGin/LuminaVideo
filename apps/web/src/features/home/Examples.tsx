/**
 * Made with Lumina: real episodes, each a still until it is pointed at or tapped, then a clip.
 * The still is a 20 KB picture with a 200-byte blurred copy drawn before it; the clip is not
 * asked for until it is wanted.
 */
import { useState } from 'react'

import { Clip } from '../../ui/Img'

export const EXAMPLES: { id: string; title: string; style: string; blur: string; like?: string }[] =
  [
    {
      id: 'ep13t',
      like: '#/create?setup=long_con',
      title: 'Antibiotics for a Cold',
      style: 'Crime Drama · The Long Con',
      blur: 'data:image/webp;base64,UklGRnwAAABXRUJQVlA4IHAAAABQBACdASoQABUAPu1iqU2ppaOiMAgBMB2JYwCdACIj6Cp85Bvv3Et7YSoQAP7wzN2FjHNrbdDAB3HhosP8NU3aSuONa4QV6m5VU6chgDt1zNiROhh/SaA37E0g81oOhTE3dRv02cOkbNhkqBgAkeAA',
    },
    {
      id: 'noodles',
      //: Origins is drawn in the paper collage look.
      like: '#/create?setup=origins',
      title: 'Noodles',
      style: 'Paper Collage',
      blur: 'data:image/webp;base64,UklGRoIAAABXRUJQVlA4IHYAAAAQBACdASoQABwAPu1iqk2ppaQiMAgBMB2JQBOgBDfxrS/DXELPId/Q4AD+1n7wG/LytFfuK2nEiLhKiJ4CsiPYSqENK0x/5Gdn/4DT/0PpJKbRtIj1ZHok/xS8gposmrn/DuGk9y1DCLPJNWQr037LKAYEAAAA',
    },
    {
      id: 'dog',
      //: Its look is a ready-made "you" in Series: a show set up in it.
      like: '#/create?setup=survive&who=historic',
      title: 'The Dog Shogun',
      style: 'Historical Cartoon',
      blur: 'data:image/webp;base64,UklGRr4AAABXRUJQVlA4ILIAAABQBACdASoQABwAPu1iqU2ppaOiMAgBMB2JYgC7AYwm7eEmbgM0h/E2z3YAAPlSJZv4AixTKQWdCSb64Z4WkA8PsmhvNq0QcbGkWOtgrwD3YfbynysszBFU0XNymd4/0t//MoeQeWPvVeOcX0CJTUxZOD/MCR6JbYSeA0iDJpzrp1GrozK+f7y/mOfJkO0Vd68Mgtcl3Bwighbr58I+EMGtl7qqv68DTD1Z/bqy1GRcAAAA',
    },
    {
      id: 'stone',
      //: Its look is a ready-made "you" in Series: a show set up in it.
      like: '#/create?setup=survive&who=caveman',
      title: 'The Stone Club',
      style: 'Prehistoric Cave',
      blur: 'data:image/webp;base64,UklGRsIAAABXRUJQVlA4ILYAAACQBACdASoQABwAPu1mqk2ppaQiMAgBMB2JagCdMoRwAc/UiyquPjYl4T7EwQAA1PUWa57BDJxYo08GZhRedANvpK0WVm+vZWVbyT4uMDYak2KjD66KkpfJmyjufv8VdChfbhVr8Tm7a1pWtwkrl4pu092hX3vVO3ErXfuUmdFQNJdRfvYopBcL/odpT5qT9GYR7+zsVwvG6+XA47gVYlgzXYG35oF3ltkBP77nd7l9qabjiTkAAA==',
    },
    {
      id: 'diamondst',
      title: 'Who Told You? Diamonds',
      style: '1930s Cartoon · in Burmese',
      blur: 'data:image/webp;base64,UklGRnQAAABXRUJQVlA4IGgAAADQAwCdASoQABUAPu1iqU2ppaOiMAgBMB2JaQDA3BtDIIGPORHNEcgA/uwBHg+yOePh78Fq+yL/UvuO9DMD92EW4z2Ee5ueZh8KJLwxrs+hogsaA2o1YhxRdPbcwxCB+S6mr60En0AAAA==',
    },
  ]

export function Examples() {
  const [playing, setPlaying] = useState<string | null>(null)
  return (
    <section className="hm-made" aria-label="Made with Lumina">
      <div className="hm-made-head">
        <h2>Made with Lumina</h2>
        <span>Make one like this in Create</span>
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
                src={`/examples/${x.id}.mp4`}
                blur={x.blur}
                tint="#111"
                playing={playing === x.id}
              />
              <b>
                {x.title}
                <small>{x.style}</small>
              </b>
            </button>
            {x.like ? (
              <a className="hm-made-like" href={x.like}>
                Make one like this
              </a>
            ) : (
              <a className="hm-made-like" href="#/create" data-soon>
                Its format is coming
              </a>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}

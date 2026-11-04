/**
 * Pictures that never jump and never flash.
 *
 * On a slow connection a card used to sit empty, then snap its picture in — or, worse, grow
 * when it arrived and push the page down. Here the box is shaped before anything is asked for
 * (its parent gives it its size), painted at once with a tint or a tiny blurred copy, and the
 * picture fades in over that only once it has decoded. Lazy and async by default, so pictures
 * below the fold wait their turn and decoding never stalls a scroll. A picture that fails keeps
 * its tint: a broken-image icon says nothing a creator can act on.
 */
import { useEffect, useRef, useState, type CSSProperties } from 'react'

import { prefersStill, useLight } from './connection'

type State = 'wait' | 'ready' | 'failed'

export function Img({
  src,
  alt = '',
  tint,
  blur,
  eager = false,
  className,
  onFail,
}: {
  src: string | null
  alt?: string
  /** What shows while it loads: a colour or a gradient. */
  tint?: string
  /** A tiny copy of the same picture, drawn blurred while the real one arrives. */
  blur?: string
  /** For the one picture that is the page: asked for at once, not when scrolled to. */
  eager?: boolean
  className?: string
  onFail?: () => void
}) {
  const [state, setState] = useState<State>('wait')
  const ref = useRef<HTMLImageElement>(null)
  useEffect(() => {
    setState('wait')
    //: Already in the cache: shown as it is, with no fade — a fade on a picture that was
    //: always there reads as the page reloading.
    const img = ref.current
    if (img?.complete && img.naturalWidth) setState('ready')
  }, [src])
  const style: CSSProperties = { background: tint }
  return (
    <span className={`ui-img${className ? ` ${className}` : ''}`} data-state={state} style={style}>
      {blur && state !== 'ready' ? (
        <img className="ui-img-blur" src={blur} alt="" aria-hidden="true" />
      ) : null}
      {src ? (
        <img
          ref={ref}
          src={src}
          alt={alt}
          loading={eager ? 'eager' : 'lazy'}
          decoding="async"
          fetchPriority={eager ? 'high' : 'auto'}
          onLoad={(e) => {
            //: Decoded before it is shown, so the fade is the picture and not a blank frame.
            const img = e.currentTarget
            void (img.decode?.() ?? Promise.resolve()).catch(() => {}).then(() => setState('ready'))
          }}
          onError={() => {
            setState('failed')
            onFail?.()
          }}
        />
      ) : null}
    </span>
  )
}

/**
 * A clip that is a picture until it is wanted.
 *
 * Its poster is an `Img`, with everything that gives; the video is not asked for at all
 * (`preload="none"`) until the pointer is on it or, where nothing hovers, it is on screen. On a
 * light connection, or for a creator who asked for less motion, it stays the picture.
 */
export function Clip({
  poster,
  src,
  tint,
  blur,
  playing,
  className,
}: {
  poster: string
  src: string
  tint?: string
  blur?: string
  /** Hovered, or chosen: the card around it decides. */
  playing: boolean
  className?: string
}) {
  const light = useLight()
  const video = useRef<HTMLVideoElement>(null)
  const [moving, setMoving] = useState(false)
  const still = light || prefersStill()
  useEffect(() => {
    const v = video.current
    if (!v || still) return
    if (playing) {
      void v.play().catch(() => {})
    } else {
      v.pause()
      setMoving(false)
    }
  }, [playing, still])
  return (
    <span className={`ui-clip${className ? ` ${className}` : ''}`}>
      <Img src={poster} tint={tint} blur={blur} />
      {still ? null : (
        <video
          ref={video}
          src={src}
          muted
          loop
          playsInline
          preload="none"
          aria-hidden="true"
          data-moving={moving || undefined}
          onPlaying={() => setMoving(true)}
        />
      )}
    </span>
  )
}

/**
 * The shape of something still on its way: a block of the size it will be, with a slow sheen.
 * Drawn where the real thing goes, so nothing moves when it arrives.
 */
export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return (
    <span
      className={`ui-skel${className ? ` ${className}` : ''}`}
      style={style}
      aria-hidden="true"
    />
  )
}

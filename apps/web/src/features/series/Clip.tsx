/**
 * A one-clip video, opened from Projects or Home: a trend, a talking avatar. There is nothing to
 * edit — the clip is the whole of it — so it is shown to watch and download, or, while it is
 * still being made, said so.
 */
import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useOneClip } from '../../api/queries'
import { IconBack } from '../../ui/icons'
import type { Place } from './Series'

export function Clip({
  id,
  onBack,
  go,
}: {
  id: string
  onBack: () => void
  go: (p: Place) => void
}) {
  const clip = useOneClip(id)
  const plan = clip.data
  const scene = plan?.scenes?.[0]
  const done = scene?.final_asset_id ?? null
  const avatar = plan?.tool === 'talking_avatar'
  const title = plan?.title || (avatar ? 'Talking avatar' : 'Trend')
  return (
    <div className="sr tr">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">{avatar ? 'Talking avatar' : 'Trends'}</span>
      <h1 className="sr-h1">{title}</h1>
      <section className="tr-make" aria-live="polite">
        {clip.isError ? (
          <p className="tk-problem">{messageOf(clip.error)}</p>
        ) : !plan ? (
          <p className="tr-wait">
            <i aria-hidden="true" />
            Opening…
          </p>
        ) : done ? (
          <div className="tr-done">
            <video src={assetUrl(done)} controls playsInline loop={!avatar} />
            <div className="sr-acts">
              <a className="ui-go" href={downloadUrl(done, `${title}.mp4`)}>
                Download
              </a>
              <button
                type="button"
                className="ui-chip"
                onClick={() => go(avatar ? { avatar: '1' } : { trends: '1' })}
              >
                Make another
              </button>
            </div>
          </div>
        ) : scene?.state === 'failed' ? (
          <p className="tk-problem">
            {scene.error || 'It could not be made this time. Your credits are back.'}
          </p>
        ) : (
          <p className="tr-wait">
            <i aria-hidden="true" />
            Making it. It shows here as soon as it is ready.
          </p>
        )}
      </section>
    </div>
  )
}

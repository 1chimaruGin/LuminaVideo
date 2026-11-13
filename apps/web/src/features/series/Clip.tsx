/**
 * A one-clip video, opened from Projects or Home: a talking avatar. There is nothing to edit —
 * the clip is the whole of it — so it is shown to watch and download, or, while it is still
 * being made, said so.
 */
import { assetUrl, downloadUrl } from '../../api/client'
import { messageOf } from '../../api/errors'
import { useOneClip } from '../../api/queries'
import { IconBack } from '../../ui/icons'
export function Clip({ id, onBack }: { id: string; onBack: () => void }) {
  const clip = useOneClip(id)
  const plan = clip.data
  const scene = plan?.scenes?.[0]
  const done = scene?.final_asset_id ?? null
  const title = plan?.title || 'Talking avatar'
  return (
    <div className="sr">
      <button type="button" className="sr-back" onClick={onBack}>
        <IconBack />
        Create
      </button>
      <span className="sr-eyebrow">Talking avatar</span>
      <h1 className="sr-h1">{title}</h1>
      <section className="oc-make" aria-live="polite">
        {clip.isError ? (
          <p className="tk-problem">{messageOf(clip.error)}</p>
        ) : !plan ? (
          <p className="oc-wait">
            <i aria-hidden="true" />
            Opening…
          </p>
        ) : done ? (
          <div className="oc-done">
            <video src={assetUrl(done)} controls playsInline />
            <div className="sr-acts">
              <a className="ui-go" href={downloadUrl(done, `${title}.mp4`)}>
                Download
              </a>
            </div>
          </div>
        ) : scene?.state === 'failed' ? (
          <p className="tk-problem">
            {scene.error || 'It could not be made this time. Your credits are back.'}
          </p>
        ) : (
          <p className="oc-wait">
            <i aria-hidden="true" />
            Making it. It shows here as soon as it is ready.
          </p>
        )}
      </section>
    </div>
  )
}

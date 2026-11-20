/**
 * The video of a project that started from its sound, while it is not here yet: its upload's
 * progress in this tab — or, where nothing in this tab is uploading it (it failed, or the tab
 * that was has been closed), the way to choose the file again (`app/arriving`).
 */
import { useQueryClient } from '@tanstack/react-query'

import { sendVideo, useArriving } from '../../app/arriving'
import { IconUpload } from '../../ui/icons'
import { sizeOf } from './lanes'
import './arriving.css'

export function Arriving({ projectId }: { projectId: string }) {
  const qc = useQueryClient()
  const going = useArriving(projectId)

  if (going && !going.failed) {
    const pct = going.total ? Math.floor((going.sent / going.total) * 100) : 0
    return (
      <div className="tk-arriving" role="status" aria-label="The video">
        <b>Uploading the video · {pct}%</b>
        <small>
          {sizeOf(going.sent)} of {sizeOf(going.total)} · the subtitles are being made from its
          sound meanwhile. Keep this tab open until it is up.
        </small>
        <span className="tk-arriving-bar" aria-hidden="true">
          <i style={{ transform: `scaleX(${going.total ? going.sent / going.total : 0})` }} />
        </span>
      </div>
    )
  }

  return (
    <div className="tk-arriving" data-missing role="status" aria-label="The video">
      <b>The video did not finish uploading</b>
      <small>
        {going?.failed ? `${going.failed} ` : ''}Its subtitles are made from its sound; choose the
        same video again to see them on it and export.
      </small>
      <label className="ui-go tk-arriving-pick">
        <IconUpload /> Choose the video again
        <input
          type="file"
          accept="video/*"
          hidden
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void sendVideo(projectId, file, qc)
          }}
        />
      </label>
    </div>
  )
}

/**
 * Speech to Text: every word heard, with its time. Listening is what Subtitle does first, so
 * a new file goes in through Subtitle, and every subtitled video's words are here to read and
 * save — as subtitles or as plain text.
 */
import { useMemo, useRef, useState } from 'react'

import { downloadSubtitles } from '../../api/client'
import { messageOf } from '../../api/errors'
import { preparingOf, usePlan, useProjects } from '../../api/queries'
import type { Studio } from '../../app/live'
import { openProject } from '../../app/steps'
import { ago, formatLength } from '../../app/time'
import { Skeleton } from '../../ui/Img'
import { startTask } from '../home/tasks'

export function Listen({ s, languageName }: { s: Studio; languageName: (code: string) => string }) {
  const projects = useProjects()
  const heard = useMemo(
    () =>
      (projects.data ?? [])
        .filter((p) => p.recipe === 'subtitle_only' && p.current_plan_id && !preparingOf(p))
        .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    [projects.data],
  )
  const [picked, setPicked] = useState<string | null>(null)
  const current = heard.find((p) => p.id === picked) ?? heard[0] ?? null
  const plan = usePlan(current?.id ?? null)
  const [saving, setSaving] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)

  const save = async (format: 'srt' | 'txt') => {
    if (!current) return
    setProblem(null)
    setSaving(format)
    try {
      await downloadSubtitles(current.id, format, current.language, current.title || 'transcript')
    } catch (err) {
      setProblem(messageOf(err, 'That could not be saved. Try again.'))
    } finally {
      setSaving(null)
    }
  }

  const lines = plan.data?.scenes ?? []

  return (
    <div className="vx-split">
      <div className="vx-main">
        {projects.isLoading ? (
          <Skeleton className="vx-skel-row" />
        ) : current ? (
          <>
            <div className="vx-filerow">
              <span className="vx-ht">
                <b>{current.title}</b>
                <small>
                  {[
                    current.source_duration_ms ? formatLength(current.source_duration_ms) : null,
                    lines.length ? `${lines.length} lines` : null,
                    languageName(current.language),
                    ago(current.created_at),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </small>
              </span>
              <button
                type="button"
                className="ui-chip"
                onClick={() =>
                  openProject(s, current.id, current.recipe, Boolean(current.exported?.length))
                }
              >
                Open in the editor
              </button>
            </div>
            <div className="vx-tx">
              {plan.isLoading ? (
                <>
                  <Skeleton className="vx-skel-line" />
                  <Skeleton className="vx-skel-line" />
                  <Skeleton className="vx-skel-line" />
                </>
              ) : (
                lines.map((x, k) => (
                  <div key={x.id} className="vx-txl">
                    <span className="vx-tt">
                      {x.source_start_ms != null
                        ? formatLength(x.source_start_ms)
                        : String(k + 1).padStart(2, '0')}
                    </span>
                    <p>{x.script_line}</p>
                  </div>
                ))
              )}
            </div>
          </>
        ) : (
          <div className="vx-empty">
            <b>Nothing heard yet</b>
            <small>Choose a video or a recording, and every word comes back with its time.</small>
          </div>
        )}
      </div>

      <aside className="vx-side">
        <div className="vx-drop vx-drop-sm">
          <span className="vx-ht">
            <b>New file</b>
            <small>Audio or video. It is heard through Subtitle.</small>
          </span>
          <button type="button" className="ui-go" onClick={() => picker.current?.click()}>
            Choose
          </button>
          <input
            ref={picker}
            type="file"
            accept="video/*,audio/*"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (f) startTask(s, 'subtitle_only', { file: f, text: '' })
            }}
          />
        </div>
        {current ? (
          <>
            <h3 className="vx-sub">Save as</h3>
            <div className="vx-chips">
              <button
                type="button"
                className="ui-chip"
                disabled={saving !== null}
                onClick={() => void save('srt')}
              >
                {saving === 'srt' ? 'Saving…' : 'Subtitles (SRT)'}
              </button>
              <button
                type="button"
                className="ui-chip"
                disabled={saving !== null}
                onClick={() => void save('txt')}
              >
                {saving === 'txt' ? 'Saving…' : 'Text'}
              </button>
            </div>
            {problem ? (
              <p className="vx-problem" role="alert">
                {problem}
              </p>
            ) : null}
          </>
        ) : null}
        {heard.length > 1 ? (
          <>
            <h3 className="vx-sub">Heard before</h3>
            <div className="vx-heard">
              {heard.slice(0, 12).map((p) => (
                <button
                  key={p.id}
                  type="button"
                  aria-pressed={p.id === current?.id}
                  onClick={() => setPicked(p.id)}
                >
                  <b>{p.title}</b>
                  <small>{ago(p.created_at)}</small>
                </button>
              ))}
            </div>
          </>
        ) : null}
        <h3 className="vx-sub">
          Speakers <span className="ui-soon">Soon</span>
        </h3>
        <p className="vx-quiet">
          Telling two or more voices apart, each line marked with who said it.
        </p>
      </aside>
    </div>
  )
}

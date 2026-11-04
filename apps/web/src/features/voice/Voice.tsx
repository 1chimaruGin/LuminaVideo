/**
 * The Voice studio: speech, voices, sound and music for videos, in the languages viewers
 * speak.
 *
 * Nine tools in one row; each opens its workspace below. The ones this server cannot do yet
 * are in the row, shut, so the studio's shape is clear and nothing pretends to work. The tool
 * open last is remembered on this device.
 */
import { useEffect, useMemo, useState, type CSSProperties } from 'react'

import { useChannel, useLanguages } from '../../api/queries'
import type { Studio } from '../../app/live'
import { PlayerProvider, usePlayer } from './audio'
import { Create } from './Create'
import { Listen } from './Listen'
import { Music } from './Music'
import { Speech } from './Speech'
import { toolOf, TOOLS, type ToolId } from './tools'
import './voice.css'

const REMEMBERED = 'lumina-voice-tool'

function remembered(): ToolId {
  try {
    return toolOf(window.localStorage.getItem(REMEMBERED) ?? '').id
  } catch {
    return 'create'
  }
}

export function Voice({ s }: { s: Studio }) {
  const [tool, setTool] = useState<ToolId>(remembered)
  const channel = useChannel()
  const langs = useLanguages()
  const speakable = useMemo(
    () => (langs.data ?? []).filter((l) => l.can_speak ?? l.can_render),
    [langs.data],
  )
  const [language, setLanguage] = useState<string | null>(null)
  //: The channel's own language first, and Burmese when it has none that can be spoken.
  const lang =
    language ??
    (speakable.some((l) => l.code === channel.data?.language) ? channel.data!.language : null) ??
    (speakable.some((l) => l.code === 'my') ? 'my' : (speakable[0]?.code ?? 'en'))

  useEffect(() => {
    try {
      window.localStorage.setItem(REMEMBERED, tool)
    } catch {
      //: Private windows: the tool is simply not remembered.
    }
  }, [tool])

  const t = toolOf(tool)
  const nameOf = (code: string) => langs.data?.find((l) => l.code === code)?.name ?? code

  return (
    <PlayerProvider>
      <div className="vx">
        <div className="vx-head">
          <span className="vx-eyebrow">Voice</span>
          <h1>Voice studio</h1>
          <p>Speech, voices and music for your videos, in the languages your viewers speak.</p>
        </div>

        <div className="vx-tools" role="tablist" aria-label="Voice tools">
          {TOOLS.map((x) => (
            <button
              key={x.id}
              type="button"
              role="tab"
              className="vx-tool"
              aria-selected={x.id === t.id}
              aria-disabled={!x.ready || undefined}
              title={x.ready ? x.line : `${x.name} is being built`}
              style={{ '--c': x.colour } as CSSProperties}
              onClick={() => x.ready && setTool(x.id)}
            >
              <span className="vx-ring">{x.icon}</span>
              <span className="vx-tool-name">{x.name}</span>
              {x.ready ? null : <span className="ui-soon">Soon</span>}
            </button>
          ))}
        </div>

        <article
          className="vx-ws vx-rim"
          style={{ '--c': t.colour } as CSSProperties}
          role="tabpanel"
        >
          <header className="vx-wsh">
            <span className="vx-ring vx-ring-big">{t.icon}</span>
            <span>
              <h2>{t.name}</h2>
              <small>{t.line}</small>
            </span>
          </header>
          <div className="vx-wsb" key={t.id}>
            {t.id === 'create' ? (
              <Create language={lang} languages={speakable} onLanguage={setLanguage} />
            ) : t.id === 'tts' ? (
              <Speech language={lang} languages={speakable} onLanguage={setLanguage} />
            ) : t.id === 'music' ? (
              <Music />
            ) : (
              <Listen s={s} languageName={nameOf} />
            )}
          </div>
          <Trouble />
        </article>
      </div>
    </PlayerProvider>
  )
}

/** Why the last sound would not play, said once, under the workspace. */
function Trouble() {
  const { failed } = usePlayer()
  return failed ? (
    <p className="vx-problem" role="alert">
      {failed}
    </p>
  ) : null
}

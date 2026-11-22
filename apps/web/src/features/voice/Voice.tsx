/**
 * The Voice studio: speech, voices, sound and music for videos, in the languages viewers
 * speak.
 *
 * Nine tools in one row; each opens its workspace below. The ones this server cannot do yet
 * are in the row, shut, so the studio's shape is clear and nothing pretends to work. The tool
 * open last is remembered on this device.
 */
import { useEffect, useMemo, useState } from 'react'

import { useChannel, useLanguages, useTraining } from '../../api/queries'
import type { Studio } from '../../app/live'
import { startTask } from '../home/tasks'
import { PlayerProvider, usePlayer } from './audio'
import { Changer } from './Changer'
import { Create } from './Create'
import { Listen } from './Listen'
import { Music } from './Music'
import { Speech } from './Speech'
import { toolOf, TOOLS, type ToolId } from './tools'
import './voice.css'

const REMEMBERED = 'lumina-voice-tool'

/** What each tool's page asks, as Home asks "What do you want to make?". */
const HEADLINE: Partial<Record<ToolId, string>> = {
  create: 'Your voice, or one of ours',
  tts: 'What should it say?',
  changer: 'Same words, a new voice',
  music: 'Music for your video',
  stt: 'Every word, with its time',
}

function remembered(): ToolId {
  try {
    return toolOf(window.localStorage.getItem(REMEMBERED) ?? '').id
  } catch {
    return 'create'
  }
}

export function Voice({ s }: { s: Studio }) {
  const [tool, setTool] = useState<ToolId>(remembered)
  //: News about their own voice opens Voice Creation, where it is.
  const news = useTraining().data?.news
  useEffect(() => {
    if (news) setTool('create')
  }, [news])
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
  //: The tools this server can do, as Home's round icons. Those still being built wait off
  //: the row rather than sitting in it shut.
  const row = (
    <div className="vx-tools vx-tasks" role="tablist" aria-label="Voice tools">
      {TOOLS.filter((x) => x.ready).map((x) => (
        <button
          key={x.id}
          type="button"
          role="tab"
          className="vx-tool"
          aria-selected={x.id === t.id}
          onClick={() => setTool(x.id)}
        >
          <span className="vx-tool-icon">{x.icon}</span>
          <b>{x.name}</b>
          <small>{x.line}</small>
        </button>
      ))}
    </div>
  )
  const nameOf = (code: string) => langs.data?.find((l) => l.code === code)?.name ?? code

  return (
    <PlayerProvider>
      <div className="vx">
        <p className="vx-hello">Voice studio · {t.name}</p>
        <h1 className="vx-h1">{HEADLINE[t.id] ?? t.name}</h1>

        {t.id === 'tts' ? (
          <Speech language={lang} languages={speakable} onLanguage={setLanguage} tools={row} />
        ) : t.id === 'create' ? (
          <Create language={lang} languages={speakable} tools={row} onTool={(id) => setTool(id)} />
        ) : t.id === 'changer' ? (
          <Changer
            language={lang}
            languages={speakable}
            onLanguage={setLanguage}
            tools={row}
            onDub={() => startTask(s, 'dub')}
          />
        ) : (
          <>
            {row}
            <article className="vx-ws" role="tabpanel" aria-label={t.name}>
              <div className="vx-wsb" key={t.id}>
                {t.id === 'music' ? <Music /> : <Listen s={s} languageName={nameOf} />}
              </div>
            </article>
          </>
        )}
        <Trouble />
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

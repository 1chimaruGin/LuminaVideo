/**
 * The Voice studio's nine tools, in the row's order. `ready` is whether this server can do it
 * today; the others show in the row, so the shape of the studio is clear, but are shut.
 */
import type { ReactNode } from 'react'

export type ToolId =
  'create' | 'tts' | 'sfx' | 'video' | 'isolate' | 'changer' | 'music' | 'stt' | 'books'

export type Tool = {
  id: ToolId
  name: string
  line: string
  colour: string
  icon: ReactNode
  ready: boolean
}

const svg = (d: ReactNode) => (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {d}
  </svg>
)

export const TOOLS: Tool[] = [
  {
    id: 'create',
    name: 'Voice Creation',
    line: 'Clone your voice or pick one',
    colour: '#ff9fd8',
    ready: true,
    icon: svg(
      <>
        <rect x="9" y="3" width="6" height="11" rx="3" />
        <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
      </>,
    ),
  },
  {
    id: 'tts',
    name: 'Text to Speech',
    line: 'Type it, hear it in any voice',
    colour: '#a99bff',
    ready: true,
    icon: svg(<path d="M4 11v2M8 8v8M12 4v16M16 8v8M20 11v2" />),
  },
  {
    id: 'sfx',
    name: 'Sound Effects',
    line: 'Any sound from a sentence',
    colour: '#ffb347',
    ready: false,
    icon: svg(
      <>
        <path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1" />
        <circle cx="12" cy="12" r="3" />
      </>,
    ),
  },
  {
    id: 'video',
    name: 'Image & Video',
    line: 'Voice, sound and music for a clip',
    colour: '#4fb5f0',
    ready: false,
    icon: svg(
      <>
        <rect x="3" y="5" width="13" height="14" rx="2" />
        <path d="m16 10 5-3v10l-5-3" />
      </>,
    ),
  },
  {
    id: 'isolate',
    name: 'Voice Isolator',
    line: 'Take the noise out',
    colour: '#39c07f',
    ready: false,
    icon: svg(
      <>
        <path d="M4 12h2M8 8v8M12 5v14M16 8v8M18 12h2" />
        <path d="M3 4l18 16" opacity=".5" />
      </>,
    ),
  },
  {
    id: 'changer',
    name: 'Voice Changer',
    line: 'Your acting, another voice',
    colour: '#ef7752',
    ready: false,
    icon: svg(
      <>
        <circle cx="9" cy="8" r="4" />
        <path d="M3 20a6 6 0 0 1 12 0M17 7l2 2 2-2M19 9V4" />
      </>,
    ),
  },
  {
    id: 'music',
    name: 'Music',
    line: 'A track that fits your video',
    colour: '#7fd8ff',
    ready: true,
    icon: svg(
      <>
        <path d="M9 18V6l11-2v12" />
        <circle cx="6" cy="18" r="3" />
        <circle cx="17" cy="16" r="3" />
      </>,
    ),
  },
  {
    id: 'stt',
    name: 'Speech to Text',
    line: 'Words and timings from audio',
    colour: '#ffe2a8',
    ready: true,
    icon: svg(<path d="M4 6h10M4 10h16M4 14h8M16 15v5M14 17h4" />),
  },
  {
    id: 'books',
    name: 'Audiobooks',
    line: 'A whole book, every character voiced',
    colour: '#c3a5ff',
    ready: false,
    icon: svg(<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 19V5M8 7h7" />),
  },
]

export const toolOf = (id: string) => TOOLS.find((t) => t.id === id && t.ready) ?? TOOLS[0]!

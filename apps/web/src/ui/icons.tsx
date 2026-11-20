/**
 * The Studio's line icons, drawn on a 24 grid at one stroke weight so they sit together.
 * Sized by the CSS around them; colour is `currentColor`.
 */
import type { ReactNode } from 'react'

function Line({ children, label }: { children: ReactNode; label?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden={label ? undefined : true}
      aria-label={label}
      role={label ? 'img' : undefined}
    >
      {children}
    </svg>
  )
}

export const IconHome = () => (
  <Line>
    <path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" />
  </Line>
)
export const IconProjects = () => (
  <Line>
    <rect x="3" y="3" width="7" height="7" rx="2" />
    <rect x="14" y="3" width="7" height="7" rx="2" />
    <rect x="3" y="14" width="7" height="7" rx="2" />
    <rect x="14" y="14" width="7" height="7" rx="2" />
  </Line>
)
export const IconSeries = () => (
  <Line>
    <rect x="3" y="8" width="18" height="12" rx="2" />
    <path d="M3 8l3-4h13l-3 4M9 4 7 8M14 4l-2 4" />
  </Line>
)
/** Create: a spark — an idea becoming a video. */
export const IconCreate = () => (
  <Line>
    <path d="M12 3v4M12 17v4M3 12h4M17 12h4M6.3 6.3l2.4 2.4M15.3 15.3l2.4 2.4M17.7 6.3l-2.4 2.4M8.7 15.3l-2.4 2.4" />
  </Line>
)
/** A bulb: one idea, explained. */
export const IconExplainer = () => (
  <Line>
    <path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.6 10.8c.6.5 1 1.2 1 2V16h5.2v-.2c0-.8.4-1.5 1-2A6 6 0 0 0 12 3Z" />
  </Line>
)
export const IconMic = () => (
  <Line>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
  </Line>
)
export const IconLibrary = () => (
  <Line>
    <path d="M4 19V5M9 19V5M14 19l-1-14M18 19l2-14" />
  </Line>
)
export const IconTheme = () => (
  <Line>
    <rect x="3" y="4" width="18" height="16" rx="3" />
    <path d="m3 16 5-5 4 4 3-3 6 6" />
    <circle cx="16" cy="9" r="1.6" />
  </Line>
)
export const IconUpload = () => (
  <Line>
    <path d="M12 16V4m-5 5 5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
  </Line>
)
export const IconLink = () => (
  <Line>
    <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" />
  </Line>
)
export const IconSubtitle = () => (
  <Line>
    <rect x="3" y="5" width="18" height="14" rx="3" />
    <path d="M7 11h10M7 15h4M13 15h4" />
  </Line>
)
export const IconDub = () => (
  <Line>
    <path d="M4 5h11v8H8l-4 3z" />
    <path d="M15 9h5v8l-3-2h-6v-2" />
  </Line>
)
export const IconRecap = () => (
  <Line>
    <rect x="3" y="4" width="18" height="12" rx="2" />
    <path d="m10 8 4 2-4 2z" />
    <path d="M7 20h10" />
  </Line>
)
export const IconClip = () => (
  <Line>
    <circle cx="6" cy="7" r="3" />
    <circle cx="6" cy="17" r="3" />
    <path d="M8.5 8.5 20 18M8.5 15.5 20 6" />
  </Line>
)
export const IconNarrate = () => (
  <Line>
    <path d="M5 4h10l4 4v12H5z" />
    <path d="M9 12h6M9 16h4" />
  </Line>
)
export const IconVoice = () => (
  <Line>
    <path d="M4 11v2M8 8v8M12 4v16M16 8v8M20 11v2" />
  </Line>
)
export const IconClose = () => (
  <Line>
    <path d="M6 6l12 12M18 6 6 18" />
  </Line>
)
export const IconCheck = () => (
  <Line>
    <path d="m6 12.5 4 4L18 8" />
  </Line>
)
export const IconBack = () => (
  <Line>
    <path d="M15 5l-7 7 7 7" />
  </Line>
)
export const IconDown = () => (
  <Line>
    <path d="m6 9 6 6 6-6" />
  </Line>
)
/** Work under way: rays around a centre. */
export const IconSpark = () => (
  <Line>
    <path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" />
  </Line>
)
export const IconFilm = () => (
  <Line>
    <rect x="3" y="4" width="18" height="16" rx="2.5" />
    <path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4" />
  </Line>
)
export const IconGlobe = () => (
  <Line>
    <circle cx="12" cy="12" r="9" />
    <path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" />
  </Line>
)
export const IconUser = () => (
  <Line>
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </Line>
)
export const IconCoin = () => (
  <Line>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v10M9 9.5c0-1 1.3-1.8 3-1.8s3 .8 3 1.8-1.3 1.6-3 2-3 1-3 2 1.3 1.8 3 1.8 3-.8 3-1.8" />
  </Line>
)
export const IconBell = () => (
  <Line>
    <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10 21h4" />
  </Line>
)
export const IconLock = () => (
  <Line>
    <rect x="4" y="10" width="16" height="11" rx="2" />
    <path d="M8 10V7a4 4 0 0 1 8 0v3" />
  </Line>
)
export const IconCamera = () => (
  <Line>
    <path d="M4 8h3l1.6-2.4h6.8L17 8h3v11H4z" />
    <circle cx="12" cy="13" r="3.5" />
  </Line>
)
export const IconOut = () => (
  <Line>
    <path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h11" />
  </Line>
)
export const IconScissors = () => (
  <Line>
    <circle cx="6" cy="6" r="2.6" />
    <circle cx="6" cy="18" r="2.6" />
    <path d="M8.2 7.6 20 17M8.2 16.4 20 7M14 12h.01" />
  </Line>
)
/** Two clips joined end to end: Combine, the mirror of Split's scissors. */
export const IconCombine = () => (
  <Line>
    <rect x="2.5" y="7" width="8" height="10" rx="1.8" />
    <rect x="13.5" y="7" width="8" height="10" rx="1.8" />
    <path d="M10.5 12h3M5.5 4h13M18.5 4v2M5.5 4v2" />
  </Line>
)
export const IconDownload = () => (
  <Line>
    <path d="M12 4v11M7 10.5l5 5 5-5M5 19.5h14" />
  </Line>
)
export const IconTrash = () => (
  <Line>
    <path d="M4.5 7h15M9.5 7V4.8h5V7M6.5 7l.9 12.2a1 1 0 0 0 1 .8h7.2a1 1 0 0 0 1-.8L17.5 7M10.2 11v5.2M13.8 11v5.2" />
  </Line>
)

/**
 * Icon set.
 *
 * One geometry for all of them: a 24px box, 1.75 stroke, round caps and joins. The export's
 * icons were 16-19px at 2px stroke, which at that size reads as a hairline rather than a
 * shape — the weight has to come down as the size goes up, not the other way around.
 */
import type { SVGProps } from 'react'

type Props = SVGProps<SVGSVGElement> & { size?: number }

function Icon({ size = 20, children, ...rest }: Props) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...rest}
    >
      {children}
    </svg>
  )
}

export const IconGrid = (p: Props) => (
  <Icon {...p}>
    <rect x="3" y="3" width="7" height="7" rx="2" />
    <rect x="14" y="3" width="7" height="7" rx="2" />
    <rect x="3" y="14" width="7" height="7" rx="2" />
    <rect x="14" y="14" width="7" height="7" rx="2" />
  </Icon>
)

export const IconFilm = (p: Props) => (
  <Icon {...p}>
    <rect x="2.5" y="4" width="19" height="16" rx="2.5" />
    <path d="M8 4v16M16 4v16M2.5 12h19M2.5 8h5.5M2.5 16h5.5M16 8h5.5M16 16h5.5" />
  </Icon>
)

export const IconSend = (p: Props) => (
  <Icon {...p}>
    <path d="M21 3 10.5 13.5" />
    <path d="M21 3l-6.5 18-4-8-8-4L21 3z" />
  </Icon>
)

export const IconWand = (p: Props) => (
  <Icon {...p}>
    <path d="M4 20 16 8" />
    <path d="m18 2-1 3-3 1 3 1 1 3 1-3 3-1-3-1-1-3zM6 9l-.7 2L3 11.7l2.3.7L6 15l.7-2.3L9 11.7 6.7 11 6 9z" />
  </Icon>
)

export const IconCoin = (p: Props) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7.5v9M9.5 10a2.5 2.5 0 0 1 2.5-2.5h.5a2 2 0 0 1 0 4h-1a2 2 0 0 0 0 4h.5a2.5 2.5 0 0 0 2.5-2.5" />
  </Icon>
)

/** Listening — a soundwave, for the stage that reads speech out of a video. */
export const IconEar = (p: Props) => (
  <Icon {...p}>
    <path d="M4 10.5v3M8 7v10M12 4.5v15M16 8v8M20 10.5v3" />
  </Icon>
)

export const IconMic = (p: Props) => (
  <Icon {...p}>
    <rect x="9" y="2.5" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v3.5" />
  </Icon>
)

/**
 * A speaker with sound coming out of it — the *voice* stage.
 *
 * Not a microphone. Nothing in this pipeline ever listens through one: the voice stage
 * synthesizes speech, it does not record it, and a mic on that step reads as "we are about to
 * capture your audio" to everyone who has used any other app.
 */
export const IconSpeak = (p: Props) => (
  <Icon {...p}>
    <path d="M4 9.5h3.5L12 5.5v13L7.5 14.5H4z" />
    <path d="M15.5 9.5a4 4 0 0 1 0 5M18 7a7.5 7.5 0 0 1 0 10" />
  </Icon>
)

/** Another video after this one: a clip with a plus — the editor's "Add Video". */
export const IconFilmPlus = (p: Props) => (
  <Icon {...p}>
    <rect x="2.5" y="5" width="13" height="14" rx="2.5" />
    <path d="M6.5 5v14M2.5 9h4M2.5 15h4M19 9v6M16 12h6" />
  </Icon>
)

export const IconPlus = (p: Props) => (
  <Icon {...p}>
    <path d="M12 5v14M5 12h14" />
  </Icon>
)

export const IconPlay = (p: Props) => (
  <Icon {...p}>
    <path d="M7 4.5v15l13-7.5-13-7.5z" />
  </Icon>
)

export const IconMore = (p: Props) => (
  <Icon {...p}>
    <circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none" />
    <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
    <circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none" />
  </Icon>
)

export const IconCheck = (p: Props) => (
  <Icon {...p}>
    <path d="m4.5 12.5 5 5 10-11" />
  </Icon>
)

export const IconChevron = (p: Props) => (
  <Icon {...p}>
    <path d="m9 5 7 7-7 7" />
  </Icon>
)

export const IconSpark = (p: Props) => (
  <Icon {...p}>
    <path d="M12 2.5 14.2 9 21 11.2 14.2 13.4 12 20l-2.2-6.6L3 11.2 9.8 9 12 2.5z" />
  </Icon>
)

export const IconPaperclip = (p: Props) => (
  <Icon {...p}>
    <path d="M20 11.5 12 19.5a5 5 0 0 1-7-7l8.5-8.5a3.4 3.4 0 0 1 4.8 4.8L9.7 17.3a1.8 1.8 0 0 1-2.5-2.5l7.8-7.8" />
  </Icon>
)

export const IconInfo = (p: Props) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 11v5.5M12 7.6v.1" />
  </Icon>
)

export const IconDownload = (p: Props) => (
  <Icon {...p}>
    <path d="M12 3.5v11M7.5 10.5 12 15l4.5-4.5M4 19h16" />
  </Icon>
)

export const IconRefresh = (p: Props) => (
  <Icon {...p}>
    <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1M20.5 4v5h-5" />
  </Icon>
)

export const IconTrash = (p: Props) => (
  <Icon {...p}>
    <path d="M4 6.5h16M9.5 6.5V4.8A1.3 1.3 0 0 1 10.8 3.5h2.4a1.3 1.3 0 0 1 1.3 1.3v1.7M6.5 6.5 7.4 20a1.5 1.5 0 0 0 1.5 1.4h6.2a1.5 1.5 0 0 0 1.5-1.4l.9-13.5" />
  </Icon>
)

export const IconType = (p: Props) => (
  <Icon {...p}>
    <path d="M4 6.5V4.5h16v2M12 4.5v15M8.5 19.5h7" />
  </Icon>
)

export const IconBack = (p: Props) => (
  <Icon {...p}>
    <path d="M15 5l-7 7 7 7" />
  </Icon>
)

export const IconMenu = (p: Props) => (
  <Icon {...p}>
    <path d="M4 7h16M4 12h16M4 17h16" />
  </Icon>
)

export const IconClose = (p: Props) => (
  <Icon {...p}>
    <path d="M6 6l12 12M18 6L6 18" />
  </Icon>
)

export const IconEye = (p: Props) => (
  <Icon {...p}>
    <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
    <circle cx="12" cy="12" r="3" />
  </Icon>
)

export const IconEyeOff = (p: Props) => (
  <Icon {...p}>
    <path d="M10.6 5.6A9.6 9.6 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 0 1-2.6 3.4M6.6 6.6C3.9 8.3 2.5 12 2.5 12S6 18.5 12 18.5c1.9 0 3.5-.6 4.9-1.5" />
    <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
    <path d="M3.5 3.5l17 17" />
  </Icon>
)

export const IconHome = (p: Props) => (
  <Icon {...p}>
    <path d="M3.5 10.5 12 3.5l8.5 7" />
    <path d="M5.5 9v10.5h13V9" />
    <path d="M10 19.5v-5h4v5" />
  </Icon>
)

export const IconUser = (p: Props) => (
  <Icon {...p}>
    <circle cx="12" cy="8" r="4" />
    <path d="M4.5 20a7.5 7.5 0 0 1 15 0" />
  </Icon>
)

export const IconUpload = (p: Props) => (
  <Icon {...p}>
    <path d="M12 20.5v-11M7.5 13.5 12 9l4.5 4.5M4 4.5h16" />
  </Icon>
)

export const IconClock = (p: Props) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5.5l3.5 2" />
  </Icon>
)

export const IconLayers = (p: Props) => (
  <Icon {...p}>
    <path d="m12 3 9 5-9 5-9-5 9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5" />
  </Icon>
)

export const IconPause = (p: Props) => (
  <Icon {...p}>
    <path d="M8 5v14M16 5v14" />
  </Icon>
)

export const IconScissors = (p: Props) => (
  <Icon {...p}>
    <circle cx="6" cy="6" r="3" />
    <circle cx="6" cy="18" r="3" />
    <path d="M8.1 8.1 20 20M8.1 15.9 20 4" />
  </Icon>
)

export const IconPencil = (p: Props) => (
  <Icon {...p}>
    <path d="M14.5 5.5l4 4M4 20l1-4.5L15.8 4.7a1.4 1.4 0 0 1 2 0l1.5 1.5a1.4 1.4 0 0 1 0 2L8.5 19 4 20z" />
  </Icon>
)

/** A line of a transcript: its time, then its words. */
export const IconLines = (p: Props) => (
  <Icon {...p}>
    <path d="M4 6.5h2M10 6.5h10M4 12h2M10 12h10M4 17.5h2M10 17.5h6" />
  </Icon>
)

/** Captions: a frame with a line of text across its foot. */
export const IconCaptions = (p: Props) => (
  <Icon {...p}>
    <rect x="3" y="4.5" width="18" height="15" rx="3" />
    <path d="M7 15.5h6M15.5 15.5H17M7 12h3" />
  </Icon>
)

/** Blur: a soft disc of dots. */
export const IconBlur = (p: Props) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="8.5" strokeDasharray="2.2 2.6" />
    <circle cx="12" cy="12" r="1" fill="currentColor" stroke="none" />
    <circle cx="8.5" cy="12" r="0.9" fill="currentColor" stroke="none" />
    <circle cx="15.5" cy="12" r="0.9" fill="currentColor" stroke="none" />
    <circle cx="12" cy="8.5" r="0.9" fill="currentColor" stroke="none" />
    <circle cx="12" cy="15.5" r="0.9" fill="currentColor" stroke="none" />
  </Icon>
)

/** Stickers: a square with its corner peeling up. */
export const IconSticker = (p: Props) => (
  <Icon {...p}>
    <path d="M14.5 20H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8.5z" />
    <path d="M14.5 20v-3.5a2 2 0 0 1 2-2H20" />
  </Icon>
)

/** Words to keep: a bookmark — kept as it is. */
export const IconKeep = (p: Props) => (
  <Icon {...p}>
    <path d="M6.5 3.5h11a1 1 0 0 1 1 1v16l-6.5-4.5-6.5 4.5v-16a1 1 0 0 1 1-1z" />
  </Icon>
)

/** Background: a frame filled with hatching. */
export const IconBackground = (p: Props) => (
  <Icon {...p}>
    <rect x="3.5" y="3.5" width="17" height="17" rx="3" />
    <path d="M3.5 12 12 3.5M3.5 19 19 3.5M8 20.5 20.5 8M15 20.5l5.5-5.5" />
  </Icon>
)

/** Music: a pair of notes. */
export const IconMusic = (p: Props) => (
  <Icon {...p}>
    <path d="M9 17.5V6l11-2v11.5" />
    <circle cx="6.5" cy="17.5" r="2.5" />
    <circle cx="17.5" cy="15.5" r="2.5" />
  </Icon>
)

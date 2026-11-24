/**
 * Provider marks for the sign-in buttons.
 *
 * These are brand assets, so they keep their own geometry and colour rather than inheriting
 * `currentColor` like the interface icons — a monochrome Google "G" is not the Google mark,
 * and identity buttons are the one place a user scans for a logo rather than reading a label.
 */
import type { SVGProps } from 'react'

type Props = SVGProps<SVGSVGElement> & { size?: number }

const box = (size: number) => ({
  width: size,
  height: size,
  viewBox: '0 0 24 24',
  'aria-hidden': true as const,
})

export const MarkGoogle = ({ size = 18, ...rest }: Props) => (
  <svg {...box(size)} {...rest}>
    <path
      fill="#4285F4"
      d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.44c-.28 1.48-1.12 2.73-2.38 3.58v2.98h3.86c2.26-2.09 3.57-5.17 3.57-8.8z"
    />
    <path
      fill="#34A853"
      d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-2.98c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09C3.26 21.3 7.31 24 12 24z"
    />
    <path
      fill="#FBBC05"
      d="M5.27 14.31c-.25-.72-.38-1.49-.38-2.31s.14-1.59.38-2.31V6.6H1.29A11.86 11.86 0 0 0 0 12c0 1.94.46 3.77 1.29 5.4l3.98-3.09z"
    />
    <path
      fill="#EA4335"
      d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.6l3.98 3.09c.95-2.85 3.6-4.94 6.73-4.94z"
    />
  </svg>
)

export const MarkApple = ({ size = 18, ...rest }: Props) => (
  <svg {...box(size)} fill="#fff" {...rest}>
    <path d="M17.05 12.54c-.03-2.9 2.37-4.29 2.48-4.36-1.35-1.98-3.46-2.25-4.21-2.28-1.79-.18-3.5 1.05-4.41 1.05-.91 0-2.31-1.03-3.8-1-1.95.03-3.75 1.13-4.75 2.88-2.03 3.52-.52 8.73 1.46 11.59.97 1.4 2.12 2.97 3.63 2.91 1.46-.06 2.01-.94 3.77-.94s2.26.94 3.8.91c1.57-.03 2.56-1.42 3.52-2.83 1.11-1.62 1.57-3.19 1.6-3.27-.04-.02-3.07-1.18-3.1-4.66zM14.2 4.1c.8-.98 1.35-2.33 1.2-3.68-1.16.05-2.57.77-3.4 1.74-.74.86-1.39 2.24-1.22 3.56 1.3.1 2.62-.66 3.42-1.62z" />
  </svg>
)

/*
 * Where a shape is posted, as the small glyph under a ratio. Monochrome, in `currentColor`,
 * unlike the sign-in marks above: here they label a size, not an identity to pick, and sit in
 * the interface's own ink as the ratio does.
 */
export const MarkTikTok = ({ size = 12, ...rest }: Props) => (
  <svg {...box(size)} fill="currentColor" {...rest}>
    <path d="M16.6 2.5c.35 2.3 1.85 3.85 4.15 4.05v3.2a7.4 7.4 0 0 1-4.1-1.25v6.3a6.3 6.3 0 1 1-6.3-6.3c.22 0 .43.01.65.04v3.24a3.1 3.1 0 1 0 2.45 3.02V2.5z" />
  </svg>
)

export const MarkYouTube = ({ size = 12, ...rest }: Props) => (
  <svg {...box(size)} fill="currentColor" fillRule="evenodd" {...rest}>
    <path d="M6.5 4.5h11A4.5 4.5 0 0 1 22 9v6a4.5 4.5 0 0 1-4.5 4.5h-11A4.5 4.5 0 0 1 2 15V9a4.5 4.5 0 0 1 4.5-4.5zM10 8.6v6.8l5.8-3.4z" />
  </svg>
)

export const MarkInstagram = ({ size = 12, ...rest }: Props) => (
  <svg {...box(size)} fill="none" stroke="currentColor" strokeWidth="2.2" {...rest}>
    <rect x="3" y="3" width="18" height="18" rx="5.5" />
    <circle cx="12" cy="12" r="4.2" />
    <circle cx="17.4" cy="6.6" r="1" fill="currentColor" stroke="none" />
  </svg>
)

export const MarkGitHub = ({ size = 18, ...rest }: Props) => (
  <svg {...box(size)} fill="#fff" {...rest}>
    <path d="M12 .5C5.37.5 0 5.87 0 12.5c0 5.3 3.44 9.8 8.21 11.39.6.11.82-.26.82-.58 0-.29-.01-1.05-.02-2.06-3.34.73-4.04-1.61-4.04-1.61-.55-1.39-1.34-1.76-1.34-1.76-1.09-.75.08-.73.08-.73 1.21.09 1.84 1.24 1.84 1.24 1.07 1.83 2.81 1.3 3.5.99.11-.78.42-1.31.76-1.61-2.67-.3-5.47-1.33-5.47-5.93 0-1.31.47-2.38 1.24-3.22-.12-.3-.54-1.52.12-3.18 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 0 1 6.01 0c2.29-1.55 3.3-1.23 3.3-1.23.66 1.66.24 2.88.12 3.18.77.84 1.24 1.91 1.24 3.22 0 4.61-2.81 5.62-5.49 5.92.43.37.81 1.1.81 2.22 0 1.6-.01 2.89-.01 3.29 0 .32.22.7.83.58A12.01 12.01 0 0 0 24 12.5C24 5.87 18.63.5 12 .5z" />
  </svg>
)

export const MarkTelegram = ({ size = 18, ...rest }: Props) => (
  <svg {...box(size)} {...rest}>
    <circle cx="12" cy="12" r="12" fill="#2AABEE" />
    <path
      fill="#fff"
      d="M5.43 11.87l11.57-4.46c.54-.2 1.01.13.83.94l-1.97 9.28c-.15.66-.54.82-1.09.51l-3-2.21-1.45 1.39c-.16.16-.29.29-.6.29l.21-3.05 5.56-5.02c.24-.21-.05-.33-.38-.12l-6.87 4.33-2.96-.92c-.64-.2-.66-.64.14-.96z"
    />
  </svg>
)

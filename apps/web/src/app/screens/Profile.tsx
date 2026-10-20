/**
 * Account.
 *
 * Deliberately quiet. These are settings that must exist and should never compete with the
 * work — so they read as a list, and the only emphasis is on the thing a creator actually
 * checks here, which is what they have made.
 */
import { useProjects, useSession } from '../../api/queries'
import type { Screen } from '../data'
import type { Studio } from '../live'
import { View } from '../Shell'
import { IconChevron } from '../icons'

/**
 * Account rows.
 *
 * `to` names the screen a row opens. A row without one is not built yet and is shown as
 * unavailable rather than as a chevron that does nothing — a settings list where half the
 * rows silently fail teaches people to stop trusting the other half.
 */
const ROWS: { label: string; value: string; to?: Screen }[] = [
  { label: 'Credits', value: '', to: 'credits' },
  { label: 'Identity kit', value: 'Voice, look, captions', to: 'identity' },
  { label: 'Your videos', value: '', to: 'projects' },
  { label: 'Connected accounts', value: 'Not connected' },
  { label: 'Notifications', value: 'When a render is done' },
  { label: 'Privacy and data', value: '' },
  { label: 'Help', value: '' },
]

/** Up to two initials, from the name's first and last words; a single word gives one. */
function initials(name: string): string {
  // Code points, not UTF-16 units, so a name starting with an emoji or astral letter keeps it whole.
  const firsts = name.split(/\s+/).filter(Boolean).map((w) => [...w][0] ?? '')
  if (!firsts.length) return '?'
  return [firsts[0], firsts.length > 1 ? firsts.at(-1) : ''].join('').toUpperCase()
}

export function Profile({ s, onSignOut }: { s: Studio; onSignOut: () => void }) {
  // The header and stats used to be literals — "Sam Rivera", 47 published, 2 series — shown to
  // every account. They come from the session and the project list now, as the menu's do.
  const session = useSession().data
  const projects = useProjects().data ?? []
  const email = session?.email ?? ''
  const name = session?.display_name?.trim() || s.channel?.name?.trim() || email.split('@')[0] || ''
  // `exported` is the list of shapes with a finished file; an empty one is still truthy.
  const published = projects.filter((p) => p.exported?.length).length

  return (
    <View mid>
      <div className="profile-head">
        <span className="avatar">{initials(name)}</span>
        <span>
          <b>{name || 'Your account'}</b>
          <span>{email}</span>
        </span>
      </div>

      {/* Videos rather than series: a channel is one series, so the count was always 1. */}
      <div className="stats">
        <div className="stat">
          <b>{published}</b>
          <span>Published</span>
        </div>
        <div className="stat">
          <b>{s.balanceKnown ? s.balance : '—'}</b>
          <span>Credits</span>
        </div>
        <div className="stat">
          <b>{projects.length}</b>
          <span>Videos</span>
        </div>
      </div>

      <div className="card">
        {ROWS.map((row) => (
          <button
            key={row.label}
            className="rowline"
            style={{ width: '100%', textAlign: 'left' }}
            disabled={!row.to}
            title={row.to ? undefined : 'Not built yet'}
            onClick={() => row.to && s.go(row.to)}
          >
            <span>{row.label}</span>
            <span className="muted" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {row.value || (row.to ? '' : 'Soon')}
              {row.to ? <IconChevron size={16} /> : null}
            </span>
          </button>
        ))}
      </div>

      <button
        className="btn block"
        onClick={onSignOut}
        style={{ marginTop: 16, color: '#ff9c8f' }}
      >
        Sign out
      </button>
    </View>
  )
}

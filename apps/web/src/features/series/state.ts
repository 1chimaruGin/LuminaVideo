/** An episode's step in words, for every list that shows episodes (Series, the Library). */
import type { EpisodeOut } from '@lumina/client'

import { WORKING } from '../../api/queries'

/** What an episode is waiting on, in a few words. */
export function stateLine(e: EpisodeOut): string {
  if (e.state === 'waiting') return 'Next in line · Autopilot starts it after the one before'
  if (e.problem && !WORKING.has(e.state)) return 'Stopped · open to try again'
  switch (e.state) {
    case 'researching':
      return 'Looking up the facts…'
    case 'facts':
      return 'Facts ready for your check'
    case 'writing':
      return 'Writing the script…'
    case 'script':
      return 'Script ready for your check'
    case 'making':
      return 'Drawing, voicing, scoring…'
    case 'rendering':
      return 'Putting the video together…'
    case 'ready':
      return 'Ready to watch'
    default:
      return 'Stopped · open to try again'
  }
}

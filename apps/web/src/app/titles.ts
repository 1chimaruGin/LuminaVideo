/**
 * A channel's saved titles: text the creator wrote once — a series' title card, its words,
 * look and place — kept so it is put on the next video from the editor's Text panel in one
 * press instead of typed again. Kept in the identity kit (`identity.titles`); only the client
 * reads them.
 */
import type { TextLayerIn } from '@lumina/client'

/** One saved title, as the identity kit keeps it (`identity.titles`). */
export type SavedTitle = {
  id: string
  /** What the creator called it in the catalog — "Drama title". */
  name: string
  /** The text layer whole, but for its id: a copy is given its own when it is put on a video. */
  layer: Omit<TextLayerIn, 'id'>
}

/** The most kept: a shelf, not an archive. */
export const TITLES_KEPT = 50

/** The saved titles in the identity kit, with anything malformed left out. */
export function titlesFrom(raw: unknown): SavedTitle[] {
  if (!Array.isArray(raw)) return []
  return raw.flatMap((t): SavedTitle[] =>
    t && typeof t === 'object' && typeof t.id === 'string' && t.layer && typeof t.layer === 'object'
      ? [
          {
            id: t.id,
            name: typeof t.name === 'string' && t.name.trim() ? t.name : 'Title',
            layer: t.layer as SavedTitle['layer'],
          },
        ]
      : [],
  )
}

/** A text layer as it is saved: everything that makes its look and place, but not its id. */
export function savedLayer(layer: TextLayerIn): SavedTitle['layer'] {
  const { id: _id, ...rest } = layer
  return rest
}

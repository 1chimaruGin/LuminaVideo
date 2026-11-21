/**
 * Who "you" is in an episode: Stick, a ready-made cartoon character, one described in words, or
 * a character from the Library. Chosen once for a show (`Setup`), or for an episode on its own
 * (`NewEpisode`); the look of the pictures follows from it.
 *
 * The pictures of the cartoon characters are frames from the style demos of Stickman Video
 * Director (MIT), whose styles they are adapted from: `public/series/who/`.
 */
import type { ReactNode } from 'react'

import type { CharacterIn } from '@lumina/client'

import { assetUrl } from '../../api/client'
import { useLibrary } from '../../api/queries'

export type Kind = 'stick' | 'beanie' | 'cozy' | 'historic' | 'caveman' | 'custom' | 'library'

export const WHO: { id: Kind; name: string; line: string; pic?: string }[] = [
  {
    id: 'stick',
    name: 'Stick',
    line: 'Sketchbook stickman, drawn the same every shot',
    pic: 'stick',
  },
  {
    id: 'beanie',
    name: 'Red Beanie',
    line: 'Modern explainer in bright story scenes',
    pic: 'beanie',
  },
  { id: 'cozy', name: 'Cozy', line: 'Round-head character in warm everyday scenes', pic: 'cozy' },
  {
    id: 'historic',
    name: 'Historical',
    line: 'Dressed for the time and place of the story',
    pic: 'historic',
  },
  { id: 'caveman', name: 'Caveman', line: 'Animal hides, fire and comic timing', pic: 'caveman' },
  { id: 'custom', name: 'Describe your own', line: 'Drawn in the style you pick' },
  { id: 'library', name: 'From your Library', line: 'A character you have already made' },
]

/** What one described or from the Library is drawn in. */
export type Style = 'cozy' | 'water' | 'clay'
export const STYLES: { id: Style; name: string }[] = [
  { id: 'cozy', name: 'Cozy cartoon' },
  { id: 'water', name: 'Watercolour storybook' },
  { id: 'clay', name: '3D clay' },
]

/** The choice as it is being made: the kind, and what a described or Library one needs. */
export type Who = { kind: Kind; description: string; item: string | null; style: Style }

export const STICK: Who = { kind: 'stick', description: '', item: null, style: 'cozy' }

/** Who can be drawn in a style of the creator's choice. */
const styled = (kind: Kind) => kind === 'custom' || kind === 'library'

export function styleName(character: unknown): string | null {
  const c = (character ?? {}) as { kind?: string; style?: string }
  if (!isKind(c.kind) || !styled(c.kind) || !c.style || c.style === 'cozy') return null
  return STYLES.find((x) => x.id === c.style)?.name ?? null
}

export function isKind(x: unknown): x is Kind {
  return WHO.some((w) => w.id === x)
}

/** A stored character (a show's, an episode's) as a choice to start from. */
export function whoOf(character: unknown): Who {
  const c = (character ?? {}) as {
    kind?: string
    description?: string
    library_item_id?: string
    style?: string
  }
  const kind = isKind(c.kind) ? c.kind : 'stick'
  return {
    style: STYLES.find((x) => x.id === c.style)?.id ?? 'cozy',
    kind,
    //: A Library character's stored words are its own (name: description), not the creator's.
    description: kind === 'custom' ? (c.description ?? '') : '',
    item: kind === 'library' ? (c.library_item_id ?? null) : null,
  }
}

export function characterIn(w: Who): CharacterIn {
  return {
    kind: w.kind,
    description: w.kind === 'custom' ? w.description.trim() : '',
    library_item_id: w.kind === 'library' ? w.item : null,
    style: styled(w.kind) ? w.style : '',
  }
}

/** What is still missing from the choice, in a few words; null when it is complete. */
export function whoMissing(w: Who): string | null {
  if (w.kind === 'custom' && w.description.trim().length < 3) return 'Say who they are'
  if (w.kind === 'library' && !w.item) return 'Pick a character'
  return null
}

/** Every look a made video can have, by the server's key (`recipe.look_prompt`), named as the
 *  setup pages name them. The one list: cards, episode heads and series all read it. */
const LOOKS: Record<string, string> = {
  collage: 'Collage',
  sketch: 'Stick figure',
  painted: 'Painted history',
  cozy: 'Cozy cartoon',
  anime: 'Anime',
  clay: '3D clay',
  water: 'Watercolour',
  cave: 'Caveman',
  minimal: 'Minimal hand-drawn',
  longcon: 'The Long Con',
  product: 'Product photo',
  pop: 'Red Beanie',
  history: 'Historical cartoon',
  sample: 'Your video’s look',
}

/** A look by its server key ("collage", "cave"); null for one it does not know. */
export function nameOfLook(key: string): string | null {
  return LOOKS[key] ?? null
}

/** A recipe's look by name; null for one it does not know. */
export function lookName(character: unknown): string | null {
  return nameOfLook((character as { look?: string } | null)?.look ?? '')
}

/** How a show or an episode looks, in a word or two: a recipe's look ("Caveman", "Collage"), or
 *  who "you" are in an older format. */
export function whoName(character: unknown): string {
  if ((character as { kind?: string } | null)?.kind === 'recipe')
    return lookName(character) ?? 'Made like your sample'
  const kind = (character as { kind?: string } | null)?.kind ?? 'stick'
  const name = WHO.find((w) => w.id === kind)?.name ?? 'Stick'
  const style = styleName(character)
  return style ? `${name} · ${style}` : name
}

/** The picture standing for "you": the preset's frame, or the Library character's own view. */
export function useWhoPicture(w: Who): string | null {
  const library = useLibrary()
  if (w.kind === 'library') {
    const view = library.data?.find((x) => x.id === w.item)?.views.find(Boolean)
    return view ? assetUrl(view) : null
  }
  const pic = WHO.find((x) => x.id === w.kind)?.pic
  return pic ? `/series/who/${pic}.webp` : null
}

/** Anyone but Stick is drawn into the pictures from a portrait: the video costs more. */
export function isCast(character: unknown): boolean {
  const kind = (character as { kind?: string } | null)?.kind
  return Boolean(kind) && kind !== 'stick'
}

export function WhoPick({
  value,
  onChange,
  lead,
  off = false,
}: {
  value: Who
  onChange: (w: Who) => void
  /** A choice of the page's own, shown first (a series made like a sample: its own look). */
  lead?: ReactNode
  /** That choice is the one made, so none of these is. */
  off?: boolean
}) {
  const library = useLibrary()
  //: Characters of the Library that are drawn and can be "you".
  const cast = (library.data ?? []).filter((x) => x.kind === 'person' && x.views.some(Boolean))
  return (
    <>
      <div className="sr-who" role="radiogroup" aria-label="Who is you">
        {lead}
        {WHO.map((w) => (
          <button
            key={w.id}
            type="button"
            role="radio"
            aria-checked={!off && value.kind === w.id}
            onClick={() => onChange({ ...value, kind: w.id })}
          >
            <span className="sr-who-pic" aria-hidden="true">
              {w.pic ? <img src={`/series/who/${w.pic}.webp`} alt="" /> : <i>+</i>}
            </span>
            <span>
              <b>{w.name}</b>
              <small>{w.line}</small>
            </span>
          </button>
        ))}
      </div>
      {!off && value.kind === 'custom' ? (
        <label className="tk-f sr-who-more">
          <span className="tk-l">Who they are</span>
          <input
            className="sr-input"
            value={value.description}
            maxLength={300}
            placeholder="A girl with a ponytail, a green raincoat and red boots"
            onChange={(ev) => onChange({ ...value, description: ev.target.value })}
          />
        </label>
      ) : null}
      {!off && value.kind === 'library' ? (
        <div className="tk-f sr-who-more">
          <span className="tk-l">Your characters</span>
          {cast.length ? (
            <div className="sr-cast">
              {cast.map((x) => (
                <button
                  key={x.id}
                  type="button"
                  aria-pressed={value.item === x.id}
                  onClick={() => onChange({ ...value, item: x.id })}
                >
                  <span>{x.views[0] ? <img src={assetUrl(x.views[0])} alt="" /> : null}</span>
                  <small>{x.name}</small>
                </button>
              ))}
            </div>
          ) : (
            <p className="tk-note">
              No characters yet. Make one in Library → Characters, then come back.
            </p>
          )}
        </div>
      ) : null}
      {!off && styled(value.kind) ? (
        <div className="tk-f sr-who-more">
          <span className="tk-l">Drawn in</span>
          <div className="chips" role="radiogroup" aria-label="Drawn in">
            {STYLES.map((x) => (
              <button
                key={x.id}
                type="button"
                className="ui-chip"
                role="radio"
                aria-checked={value.style === x.id}
                aria-pressed={value.style === x.id}
                onClick={() => onChange({ ...value, style: x.id })}
              >
                {x.name}
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </>
  )
}

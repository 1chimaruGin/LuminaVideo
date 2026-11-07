/**
 * The composition every Series episode is rendered as (`Recipe`), given its whole episode as props by the server;
 * the defaults here only let the studio open without one. (Could You Survive?'s own `Survive` composition, with
 * Stick drawn by code, went on 6 Nov 2026: the format is a recipe with its extras now.)
 */
import { Composition } from 'remotion'
import { Con, conMetadata, type ConProps } from './Con'
import { Recipe, recipeMetadata, type RecipeProps } from './Recipe'

const NOTHING: RecipeProps = {
  dir: 'ep',
  length: 1,
  shots: [{ start: 0, end: 1, pic: null, clip: null }],
  subs: [],
  voice: 'voice.wav',
  music: null,
  language: 'en',
}

export function Root() {
  return (
    <>
      <Composition
        id="Recipe"
        component={Recipe}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={30}
        defaultProps={NOTHING}
        calculateMetadata={recipeMetadata}
      />
      {/* The Long Con: its episode's files are read from `ep/` by its metadata. */}
      <Composition
        id="Con"
        component={Con}
        width={1080}
        height={1920}
        fps={30}
        durationInFrames={1}
        defaultProps={{ episode: '', dir: 'ep' } as ConProps}
        calculateMetadata={conMetadata}
      />
    </>
  )
}

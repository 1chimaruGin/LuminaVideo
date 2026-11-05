/**
 * The compositions a Series episode can be rendered as. Each is given its whole episode as props by the server;
 * the defaults here only let the studio open without one.
 */
import { Composition } from 'remotion'
import { Survive, surviveMetadata, type SurviveProps } from './Survive'

const EMPTY: SurviveProps = {
  dir: 'ep',
  shots: [{ bg: 'paper', clock: '00:00', health: 1, stick: 'stand' }],
  beats: [{ text: '', start: 0, end: 1, words: [] }],
  subs: {},
  length: 1,
  clock: { label: 'SURVIVAL CLOCK', limit: '24:00', last: "YOU'D LAST" },
}

export function Root() {
  return (
    <Composition
      id="Survive"
      component={Survive}
      width={1080}
      height={1920}
      fps={30}
      durationInFrames={60}
      defaultProps={EMPTY}
      calculateMetadata={surviveMetadata}
    />
  )
}

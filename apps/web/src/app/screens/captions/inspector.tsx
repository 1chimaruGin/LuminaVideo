/**
 * The subtitle editor's inspector, pane by pane: the words selected in the transcript, the line
 * on screen, the captions' look, the voice, and the sound.
 *
 * Each pane is handed the studio (`s`) and only what the screen works out for it — the line in
 * focus, the caption looks, the music's state — so a pane can be read on its own. The Text,
 * Blur and Background panes are `panels.tsx`'s.
 */
import type { ComponentProps, ReactNode } from 'react'

import type { LanguageOut, TextStyleOut, VoiceOut } from '@lumina/client'

import { SIZE_MAX, SIZE_MIN } from '../../data'
import { IconClose } from '../../icons'
import type { Studio } from '../../live'
import { formatPosition, formatTimecode } from '../../time'
import { Voices } from '../../Voices'
import { type Cue, inside, lineCeiling, lineIn, voiceWorking } from './model'
import {
  CaptionWidth,
  EffectPicker,
  FormatBasics,
  FormatPicker,
  MAX_TRACKS,
  MusicPanel,
  NameAs,
  SliderField,
  SubtitlesPicker,
  VoiceSpeed,
} from './panels'
import { STYLE_DEFAULTS, cssObject } from './Preview'
import { Select } from '../../../ui/Select'
import { CueText, TimeStep } from './Row'
import { VoiceOverPanel } from './voiceovers'

/** Words picked in the transcript: what to do with them — spell, keep, or cut. */
export function SelectionPane({
  s,
  count,
  ms,
  text,
  into,
  naming,
  onClear,
  onCut,
}: {
  s: Studio
  /** How many words, and how long they play. */
  count: number
  ms: number
  /** The words as the line writes them. */
  text: string
  /** The language they are translated into, with its name, when the video is translated. */
  into: { code: string; name: string } | null
  /** The phone's "Translate as…" brought the panel here: open the spelling box. */
  naming: boolean
  onClear: () => void
  onCut: () => void
}) {
  return (
    <div className="ed2-sel">
      {/* Closed as the other panels are, from the × at the top right: it lets the words go,
          and the panel that was here comes back. */}
      <header className="ed2-line-head">
        <span className="ed2-eyebrow">
          {count} {count === 1 ? 'word' : 'words'} selected · {(ms / 1000).toFixed(1)} s
        </span>
        <button
          type="button"
          className="ed2-icon sm ed2-close"
          aria-label="Clear the selection"
          title="Clear the selection (Esc)"
          onClick={onClear}
        >
          <IconClose size={14} />
        </button>
      </header>
      <p>“{text}”</p>
      {/*
       * On a translated video, how the words are translated first and cutting them last, as the
       * phone's bar orders them: picking words there is far more often to fix a name than to
       * cut. Not for a stop or a dash on its own: nothing would be left to keep.
       */}
      {into && text ? (
        <>
          <NameAs
            //: Remounted open when the phone's "Translate as…" brought it here.
            key={`${text}:${naming}`}
            open={naming}
            language={into.name}
            onSave={(spelled) => {
              s.rememberName(text, into.code, spelled)
              onClear()
            }}
          />
          <button
            type="button"
            className="btn sm"
            disabled={s.glossary.some((g) => g.toLowerCase() === text.toLowerCase())}
            onClick={() => {
              s.setGlossary([...s.glossary, text])
              onClear()
            }}
          >
            Keep {count === 1 ? 'this word' : 'these words'} untranslated
          </button>
        </>
      ) : null}
      <button type="button" className={`btn sm${into && text ? ' quiet' : ' primary'}`} onClick={onCut}>
        Cut from the video <kbd>⌫</kbd>
      </button>
      <small>Cutting is instant and free. The voice and captions close the gap on their own.</small>
    </div>
  )
}

/**
 * The line on screen: its words, its voice, its timing and its look. With no lines yet, a way
 * to add the first.
 */
export function LinePane({
  s,
  focus,
  focusAt,
  focusIn,
  focusOut,
  cues,
  duration,
  tracks,
  voiced,
  voiceNow,
  rushed,
  rate,
  looks,
  close,
  onStep,
  onSeek,
  onHear,
  onOpen,
  onAddFirst,
}: {
  s: Studio
  focus: Cue | null
  focusAt: number
  /** Its In and Out as last set here, ahead of the save — see `useLineFocus`. */
  focusIn: number
  focusOut: number
  cues: readonly Cue[]
  duration: number
  tracks: string[]
  voiced: boolean
  voiceNow: VoiceOut | null
  /** Whether it is too fast to read in this language, and at how many characters a second. */
  rushed: boolean
  rate: number
  looks: TextStyleOut[]
  close: ReactNode
  onStep: (startMs: number, endMs: number) => void
  onSeek: (ms: number) => void
  onHear: (cue: Cue) => void
  onOpen: (pane: 'voice' | 'look') => void
  onAddFirst: () => void
}) {
  if (!focus) {
    return (
      <div className="ed2-line">
        <span className="ed2-eyebrow">No lines yet</span>
        <button type="button" className="btn sm" onClick={onAddFirst}>
          Add a line
        </button>
      </div>
    )
  }
  return (
    <div className="ed2-line">
      <header className="ed2-line-head">
        <span className="ed2-eyebrow">Line {String(focusAt + 1).padStart(2, '0')}</span>
        <span className="ed2-num">
          {formatTimecode(focus.startMs, 1)} – {formatTimecode(focus.endMs, 1)}
        </span>
        {close}
      </header>
      <label className="ed2-field">
        <span>On screen and spoken</span>
        <CueText
          key={focus.id}
          code={tracks[0]!}
          secondary={false}
          text={lineIn(focus, tracks[0]!, s.sourceLanguage)}
          label={`Line ${focusAt + 1}`}
          onText={(text) => s.setCaptionText(focus.sceneId, text)}
        />
      </label>
      {tracks.slice(1).map((code) => (
        <p key={code} className="ed2-also-line" lang={code}>
          {lineIn(focus, code, s.sourceLanguage)}
        </p>
      ))}
      {voiced ? (
        <div className="ed2-voice">
          <div className="ed2-row">
            <span>
              {voiceNow
                ? `Voice · ${voiceNow.name || voiceNow.character}${
                    voiceNow.quality ? `, ${voiceNow.quality[0]!.toUpperCase()}${voiceNow.quality.slice(1)}` : ''
                  }`
                : 'No voice chosen yet'}
            </span>
            <button
              type="button"
              className="ed2-icon ed2-ring"
              onClick={() => onHear(focus)}
              aria-label="Hear this line"
              title="Hear this line"
            >
              <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true">
                <path d="M3 2l7 4-7 4z" fill="currentColor" />
              </svg>
            </button>
          </div>
          <small>
            {s.voiceState === 'ready'
              ? 'Edit a line and only that line is voiced again.'
              : s.voiceState === 'stale'
                ? 'Some lines changed since the voice was made.'
                : 'The voice is made from these lines once they read right.'}
          </small>
          <button type="button" className="ed2-link" onClick={() => onOpen('voice')}>
            {s.voiceState === 'ready' ? 'Voice, speed and sound' : 'Choose and make the voice'}
          </button>
        </div>
      ) : null}
      <hr className="ed2-rule" />
      <div className="ed2-group">
        <span className="ed2-lab">Timing</span>
        <div className="ed2-inout">
          {/*
           * Each edge typed, or stepped with − and +: a tenth of a second a press, a second with
           * Shift. After a step the preview goes to the edge that moved. [ and ] set them from
           * the playhead while it plays.
           */}
          <div className="ed2-tc" title="Or press [ while it plays to start the line there">
            <span>In</span>
            <TimeStep
              ms={focusIn}
              min={cues[focusAt - 1]?.endMs ?? 0}
              max={focusOut - 200}
              label={`Line ${focusAt + 1} starts`}
              onChange={(v) => onStep(v, focusOut)}
              onStep={(v) => onSeek(inside(v, focusOut))}
            />
          </div>
          <div className="ed2-tc" title="Or press ] while it plays to end the line there">
            <span>Out</span>
            <TimeStep
              ms={focusOut}
              min={focusIn + 200}
              //: On a dub, past the next line's start: it is pushed along (`lineCeiling`).
              max={lineCeiling(cues, focusAt, duration, s.recipe === 'dub' || s.recipe === 'recap')}
              label={`Line ${focusAt + 1} ends`}
              onChange={(v) => onStep(focusIn, v)}
              onStep={(v) => onSeek(Math.max(focusIn, v - 400))}
            />
          </div>
        </div>
        {/* A dub's line its voice is cut off in: how long it takes to say, and the time to
            give it in one press — Out moved on, the next line pushed along as far as needed. */}
        {(() => {
          const line = cues[focusAt]
          const needs = line ? s.voiceCutNeeds[line.sceneId] : undefined
          if (!line || needs === undefined) return null
          const want = focusIn + needs + VOICE_ROOM_MS
          const most = lineCeiling(cues, focusAt, duration, true)
          const end = Math.min(want, most)
          return (
            <div className="ed2-voice-room">
              <span>
                The voice needs {(needs / 1000).toFixed(1)}s here and has{' '}
                {((focusOut - focusIn) / 1000).toFixed(1)}s.
                {want > most ? ' The next line can only give part of that — shorten the words too.' : ''}
              </span>
              {end > focusOut ? (
                <button type="button" className="chip" onClick={() => onStep(focusIn, end)}>
                  Give it {((end - focusIn) / 1000).toFixed(1)}s
                </button>
              ) : null}
            </div>
          )
        })()}
        <span className="ed2-read" data-warn={rushed || undefined}>
          <i aria-hidden="true" />
          {rushed ? 'Too fast to read' : 'Easy to read'} · {rate} {rate === 1 ? 'character' : 'characters'} a
          second
        </span>
      </div>
      <hr className="ed2-rule" />
      <div className="ed2-group">
        <span className="ed2-lab">Caption look</span>
        <div className="ed2-looks" role="radiogroup" aria-label="Caption look">
          {looks.map((x) => (
            <button
              key={x.id}
              type="button"
              role="radio"
              aria-checked={x.id === s.captionStyle}
              title={x.name}
              onClick={() => s.setCaptionFormat({ style: x.id, ...STYLE_DEFAULTS })}
            >
              <em style={{ ...cssObject(x.css), fontSize: '13px', lineHeight: 1 }}>Aa</em>
            </button>
          ))}
        </div>
        <button type="button" className="ed2-link" onClick={() => onOpen('look')}>
          Fonts, colours and more
        </button>
      </div>
    </div>
  )
}

/**
 * The captions' look: every line shifted at once, the caption style, and the languages burnt
 * onto the video.
 */
export function LookPane({
  s,
  lines,
  duration,
  onCover,
  typefaces,
  styles,
  tracks,
  languages,
  original,
}: {
  s: Studio
  /** How many lines there are, for the style card's heading. */
  lines: number
  duration: number
  onCover: (level: Studio['captionCover']) => void
  typefaces: ComponentProps<typeof FormatBasics>['typefaces']
  styles: TextStyleOut[]
  tracks: string[]
  languages: LanguageOut[]
  original: ComponentProps<typeof SubtitlesPicker>['original']
}) {
  return (
    <>
      {/*
       * Every line moved together, earlier or later — at the top, where it is found first:
       * captions out of step with the speech is the commonest fix.
       */}
      <div className="ed2-shift">
        <span className="ed-shift" role="group" aria-label="Move every line">
          <small>Shift all</small>
          {[-500, -100, 100, 500].map((by) => (
            <button key={by} onClick={() => s.shiftCues(by)}>
              {by > 0 ? '+' : '−'}
              {Math.abs(by) / 1000}s
            </button>
          ))}
          <button
            type="button"
            className="ed-shift-reset"
            disabled={!s.shiftedMs}
            title={s.shiftedMs ? 'Put every line back where it was before shifting' : 'Nothing shifted'}
            onClick={s.resetShift}
          >
            Reset
            {s.shiftedMs ? (
              <i>
                {' '}
                {s.shiftedMs > 0 ? '+' : '−'}
                {Math.abs(s.shiftedMs) / 1000}s
              </i>
            ) : null}
          </button>
        </span>
      </div>
      {/*
       * The captions' settings as the design's editor tools lay them out: one card each for the
       * style, the languages burnt in, and the words that stay as written. The pace is over the
       * words, in the list on the left.
       */}
      <section className="ed2-card" aria-label="Caption style">
        <header>
          <b>Caption style</b>
          <small>
            {lines} lines · {formatPosition(duration)}
          </small>
        </header>
        {/*
         * How the caption moves. Word by word is the short-form convention; still is what
         * anything read rather than skimmed wants, and the cheaper render. A list rather than
         * two buttons: more effects are coming.
         */}
        <div className="ed2-style-row ed-layer-tools">
          <span className="ed2-size-label">Effect</span>
          <EffectPicker
            value={s.captionKaraoke ? 'karaoke' : 'still'}
            onChange={(id) => s.setCaptionKaraoke(id === 'karaoke')}
          />
        </div>
        {/*
         * How many rows a caption may take. On one row a longer line is shown in pieces, one
         * after another while its words are said; the export and the subtitle file match.
         */}
        <div className="ed2-style-row ed-layer-tools">
          <span className="ed2-size-label">Rows</span>
          <div className="ed2-seg" role="radiogroup" aria-label="Rows per subtitle">
            {([1, 2] as const).map((rows) => (
              <button
                key={rows}
                type="button"
                role="radio"
                aria-checked={s.captionRows === rows}
                onClick={() => s.setCaptionRows(rows)}
              >
                {rows === 1 ? 'One' : 'Two'}
              </button>
            ))}
          </div>
        </div>
        {/*
         * The footage's own subtitles, hidden: the picture behind the caption box blurred, for
         * the whole video. Move the captions onto the old ones and the blur follows.
         */}
        <div className="ed2-style-row ed-layer-tools ed2-cover">
          <span className="ed2-size-label">Cover old subtitles</span>
          <button
            type="button"
            role="switch"
            className="subs-switch"
            aria-checked={s.captionCover !== 'off'}
            aria-label="Cover the subtitles already in the video"
            onClick={() => onCover(s.captionCover === 'off' ? 'soft' : 'off')}
          >
            <i />
          </button>
          {s.captionCover !== 'off' ? (
            <div className="ed2-seg" role="radiogroup" aria-label="How hard to blur">
              {(['soft', 'medium', 'hard'] as const).map((level) => (
                <button
                  key={level}
                  type="button"
                  role="radio"
                  aria-checked={s.captionCover === level}
                  onClick={() => onCover(level)}
                >
                  {level === 'soft' ? 'Soft' : level === 'medium' ? 'Medium' : 'Hard'}
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <div className="ed2-style-row ed-layer-tools">
          {/*
           * How wide the lines may run before they wrap, as a share of the frame — set here
           * rather than by handles on an invisible box over the picture.
           */}
          <span className="ed2-size-label">Width</span>
          <CaptionWidth value={s.captionWidth} onCommit={(width) => s.setCaptionBox({ width })} />
          <FormatBasics
            noun="captions"
            sizeLabel="Caption size"
            typefaces={typefaces}
            sizes={[SIZE_MIN, SIZE_MAX]}
            value={{
              size: s.captionScale,
              typeface: s.captionTypeface,
              bold: s.captionBold,
              italic: s.captionItalic,
            }}
            onChange={s.setCaptionFormat}
          />
          {/* Preset, fill, outline, plate and shadow — behind one button, under font and size. */}
          <FormatPicker
            inline
            label="Caption format"
            //: The renderer's own list and CSS — the one text layers use — so every preset is
            //: offered to both, drawn as it burns in.
            looks={styles.map((c) => ({
              id: c.id,
              name: c.name,
              style: { ...cssObject(c.css), fontSize: '13px', lineHeight: 1 },
              defaults: c.defaults,
            }))}
            value={{
              style: s.captionStyle,
              size: s.captionScale,
              typeface: s.captionTypeface,
              bold: s.captionBold,
              italic: s.captionItalic,
              color: s.captionColor,
              background: s.captionBackground,
              backgroundOpacity: s.captionBackgroundOpacity,
              shadow: s.captionShadow,
              shadowBlur: s.captionShadowBlur,
              stroke: s.captionStroke,
              strokeWidth: s.captionStrokeWidth,
              ring: s.captionRing,
              ringWidth: s.captionRingWidth,
              highlight: s.captionHighlight,
            }}
            onChange={s.setCaptionFormat}
          />
        </div>
      </section>
      {/*
       * Which languages are burnt onto the video, in order. With the captions, not the voice:
       * it decides what is *read*, never what is heard.
       */}
      <section className="ed2-card" aria-label="Subtitles on the video">
        <header>
          <b>Subtitles on the video</b>
          <small>Up to {MAX_TRACKS}</small>
        </header>
        <SubtitlesPicker
          inline
          tracks={tracks}
          languages={languages}
          busy={s.settingTracks}
          problem={s.tracksProblem}
          onChange={s.setTracks}
          original={original}
        />
      </section>
    </>
  )
}

/**
 * The voice: on a subtitled video, a way to add one; on a dub or a narration, who speaks,
 * making the speech, and its pace and loudness.
 */
/** A little past the time a cut line's voice takes, so the next line's breath fits too. */
const VOICE_ROOM_MS = 150

/** How many line numbers the voice panel lists before it says how many more there are. */
const UNSPOKEN_SHOWN = 24

/**
 * The lines "Generate again" will speak, by number — the ones reworded since the voice was
 * made. Each takes the playhead to its line, so what changed can be read before it is spoken.
 * A line said twice with the same words is listed twice, though it is spoken once.
 */
function UnspokenLines({
  ids,
  cues,
  onGo,
}: {
  ids: readonly string[]
  cues: readonly Cue[]
  onGo: (cue: Cue) => void
}) {
  const first = new Map<string, number>()
  cues.forEach((c, at) => {
    if (!first.has(c.sceneId)) first.set(c.sceneId, at)
  })
  //: A line cut out of the video has no place to go to, and is spoken for nothing it shows.
  const found = ids.flatMap((id) => {
    const at = first.get(id)
    return at === undefined ? [] : [at]
  })
  if (!found.length) return null
  return (
    <div className="ed-unspoken" role="group" aria-label="Lines to speak">
      <span>{found.length === 1 ? 'Line to speak' : 'Lines to speak'}</span>
      {found.slice(0, UNSPOKEN_SHOWN).map((at) => (
        <button
          key={cues[at]!.id}
          type="button"
          title={cues[at]!.text}
          aria-label={`Go to line ${at + 1}`}
          onClick={() => onGo(cues[at]!)}
        >
          {at + 1}
        </button>
      ))}
      {found.length > UNSPOKEN_SHOWN ? <small>and {found.length - UNSPOKEN_SHOWN} more</small> : null}
    </div>
  )
}

export function VoicePane({
  s,
  lines,
  lastEndMs,
  cues,
  voiced,
  dubbing,
  narrating,
  recapping,
  onGoToLine,
}: {
  s: Studio
  /** How many lines there are, and where the last ends — what the voice's price is for. */
  lines: number
  lastEndMs: number
  /** The lines as shown, to number the ones the voice has still to speak. */
  cues: readonly Cue[]
  voiced: boolean
  dubbing: boolean
  narrating: boolean
  recapping: boolean
  /** Take the playhead to a line, and show it. */
  onGoToLine: (cue: Cue) => void
}) {
  return (
    <>
      {s.recipe === 'subtitle_only' ? (
        //: Laid out as the Text section is: what it is, and "+ Add" at the end.
        <section className="ed-layers" aria-label="Voice">
          <header>
            <b>Voice</b>
            <small>Speak these subtitles in a new voice</small>
            <button
              type="button"
              disabled={s.switchingLane}
              title="Makes this video a dub. Your captions, edits and look stay as they are."
              onClick={() => s.switchLane('dub')}
            >
              {s.switchingLane ? 'Adding…' : '+ Add voice'}
            </button>
          </header>
        </section>
      ) : null}
      {dubbing || narrating ? (
        <section className="ed-layers ed-dub" aria-label="Voice">
          <header>
            <b>Voice</b>
            <small>
              {narrating ? 'Who reads your script' : recapping ? 'Who tells the recap' : 'Who says it in the new language'}
            </small>
            {/* Back to a subtitled video: the original sound, the captions kept. */}
            {dubbing ? (
              <button
                type="button"
                className="linky ed-remove-voice"
                disabled={s.switchingLane}
                title="Go back to subtitles only, with the video's own sound. The voice is kept in case you add it again."
                onClick={() => s.switchLane('subtitle_only')}
              >
                Remove voice
              </button>
            ) : null}
          </header>
          {/*
           * `planLanguage`, not `language`. The second is the *channel's* language — what this
           * creator usually works in — and passing it here asked for voices for the wrong
           * language and previewed them reading the wrong one: a creator dubbing into Burmese
           * pressed play on a voice and heard an English sentence.
           *
           * The voice and the button that speaks the subtitles in it, on one row: picking a
           * voice and generating it are one decision made in that order. The status line stays
           * under the row, where there is room for it.
           */}
          <Voices
            projectId={s.projectId ?? ''}
            language={s.planLanguage}
            picked={s.voiceId}
            priceKey={`${lines}:${lastEndMs}:${s.voiceState}`}
            speaksAs={s.narratorGender}
          >
            {voiced ? (
              <button
                type="button"
                className={`ed-gen ${s.voiceState === 'ready' ? 'chip' : 'chip primary'}`}
                disabled={!s.voiceId || s.generatingVoice || s.voiceState === 'ready'}
                aria-busy={s.generatingVoice || undefined}
                title={!s.voiceId ? 'Pick a voice first' : 'Speak the subtitles as they are now, in the voice you picked'}
                onClick={s.generateVoice}
              >
                {s.generatingVoice ? (
                  <>
                    <span className="spinner" aria-hidden="true" />
                    {s.voiceState === 'stale' && !s.voiceUnspoken ? 'Moving' : 'Generating'}
                  </>
                ) : s.voiceState === 'ready' ? (
                  'Voice up to date'
                ) : s.voiceState === 'stale' && s.voiceUnspoken ? (
                  `Generate again · ${s.voiceUnspoken} ${s.voiceUnspoken === 1 ? 'line' : 'lines'}`
                ) : s.voiceState === 'stale' ? (
                  'Generate again'
                ) : (
                  'Generate voice'
                )}
              </button>
            ) : null}
          </Voices>
          {voiced ? (
            <span className="ed2-voice-links">
              <button type="button" className="linky" onClick={() => s.go('voices')}>
                Browse every voice
              </button>
              <button type="button" className="linky" onClick={() => s.go('voice')}>
                Use your own voice
              </button>
            </span>
          ) : null}
          {voiced ? (
            <small className="ed-hear-note">
              {s.voiceProblem
                ? s.voiceProblem
                : s.generatingVoice
                  ? s.voiceState === 'stale' && !s.voiceUnspoken
                    ? 'Moving the voice to your new timing…'
                    : voiceWorking(s.voiceProgress, s.voiceUnspoken || lines)
                  : !s.voiceId
                    ? 'Pick a voice, then generate it from your subtitles.'
                    : s.voiceState === 'ready'
                      ? 'On the timeline under the clips. Press play to hear it.'
                      : s.voiceState === 'stale' && s.voiceUnspoken
                        ? 'Some lines were reworded since. Generate again to speak just those — the rest are kept.'
                        : s.voiceState === 'stale'
                          ? 'Following your timing changes…'
                          : narrating
                            ? 'Check your script first — the voice reads it as it is, and its timing follows.'
                            : 'Check the subtitles first — the voice says them as they are.'}
              {/* A price not met has one way forward, so it is offered beside it. */}
              {s.voiceProblem && s.voiceShort ? (
                <>
                  {' '}
                  <button type="button" className="linky" onClick={() => s.go('credits')}>
                    Get credits
                  </button>
                </>
              ) : null}
            </small>
          ) : null}
          {voiced && s.generatingVoice && s.voiceProgress?.step === 'speak' && s.voiceProgress.of ? (
            <progress
              className="ed-voice-progress"
              max={s.voiceProgress.of}
              value={s.voiceProgress.done ?? 0}
              aria-label="Lines spoken"
            />
          ) : null}
          {voiced && s.voiceState === 'stale' && s.voiceUnspokenLines.length > 0 && !s.generatingVoice ? (
            <UnspokenLines ids={s.voiceUnspokenLines} cues={cues} onGo={onGoToLine} />
          ) : null}
          {/* Lines the voice could not say to the end in their time: counted here, and marked
              red in the list, to review and fix one by one. */}
          {dubbing && !s.generatingVoice && s.voiceCutLines.length > 0 ? (
            <small className="ed-hear-note ed-cut-note">
              {s.voiceCutLines.length === 1 ? 'One line is' : `${s.voiceCutLines.length} lines are`} cut off before the
              voice finishes — marked red in the list. Shorten the words or give the line more time and it is no longer
              marked; generate again to hear it.
            </small>
          ) : null}
          {voiced ? (
            /*
             * The voice's own sound: its pace, pitch kept, and its loudness. Both are applied to
             * the speech already made, so a change re-places it on the timeline by itself and
             * speaks nothing again. Here, under the voice, so they cannot be read as settings of
             * the original audio beside them — which is how they read when the two shared a row.
             * One to a row: side by side in the narrow panel, each slider was too short to set.
             */
            <div className="ed-dubmix">
              <VoiceSpeed value={s.dubAudio.speed} onChange={(speed) => s.setDubAudio({ ...s.dubAudio, speed })} />
              <SliderField
                label="Volume"
                name="Voice volume"
                unit="%"
                value={Math.round(s.dubAudio.voice_volume * 100)}
                min={0}
                max={200}
                barMin={0}
                barMax={200}
                step={5}
                ticks={[0, 50, 100, 150, 200]}
                onChange={(pct) => s.setDubAudio({ ...s.dubAudio, voice_volume: pct / 100 })}
              />
              {/* Off by default: the words are the creator's, and rewording them is theirs to
                  ask for — here for every generate, or once with "Fix the pace". */}
              {dubbing ? (
                <label
                  className="ed-dubmix-fade"
                  title="When a line takes longer to say than its time on screen, rewrite it shorter as the voice is made. Reset pace puts the words back."
                >
                  <input
                    type="checkbox"
                    checked={s.dubAudio.fit_lines}
                    onChange={(e) => s.setDubAudio({ ...s.dubAudio, fit_lines: e.target.checked })}
                  />
                  Shorten lines too long to say
                </label>
              ) : null}
            </div>
          ) : null}
        </section>
      ) : null}
      {/* The original sound and the music are the Audio panel's, not repeated here. */}
    </>
  )
}

/**
 * The sound: the video's own, as a track beside the voice and the music, and the music.
 *
 * The video's own sound is on every lane but a narration, which has none. Under a dub it is
 * kept between lines by default — the music and the room are part of the video — or muted
 * throughout, for footage whose only sound is the speech being replaced. With no voice there is
 * only its level, the same setting as the slider on the clips' timeline row.
 */
export function AudioPane({
  s,
  narrating,
  dubbing,
  voiced,
  musicProblem,
  onPlaceMusic,
  playhead,
  onSeek,
}: {
  s: Studio
  narrating: boolean
  dubbing: boolean
  voiced: boolean
  musicProblem: ComponentProps<typeof MusicPanel>['problem']
  onPlaceMusic: ComponentProps<typeof MusicPanel>['onPlace']
  /** Where the playhead is, in the finished video: where a voice-over goes. */
  playhead: () => number
  onSeek: (ms: number) => void
}) {
  const mutedThroughout = dubbing && s.dubAudio.original === 'off'
  return (
    <>
      {!narrating ? (
        <section className="ed-layers ed-original" aria-label="Original audio">
          <header>
            <b>Original audio</b>
            <small>{dubbing ? 'The video’s own sound, under the voice' : 'The video’s own sound'}</small>
          </header>
          <div className="ed-dubmix">
            {/* One to a row, as the voice and the music are; the volume first, as theirs is.
                Nothing to set while it is muted throughout: shown, but out of play. */}
            <div
              className="ed-original-level"
              data-off={mutedThroughout || undefined}
              aria-disabled={mutedThroughout || undefined}
              title={mutedThroughout ? 'Muted throughout — choose “Muted under the voice” to hear it' : undefined}
            >
              <SliderField
                label="Volume"
                name="Original volume"
                unit="%"
                value={Math.round(s.dubAudio.volume * 100)}
                min={0}
                max={200}
                barMin={0}
                barMax={200}
                step={5}
                ticks={[0, 50, 100, 150, 200]}
                onChange={(pct) => s.setDubAudio({ ...s.dubAudio, volume: pct / 100 })}
              />
            </div>
            {dubbing ? (
              <div className="ed-dubmix-voice">
                <div className="lang">
                  <span>When the voice speaks</span>
                  <Select
                    className="ed-sel"
                    label="When the voice speaks"
                    value={s.dubAudio.original}
                    groups={[
                      {
                        choices: [
                          //: The default: nothing done to it — the volume above is all there is.
                          { value: 'kept', label: 'Kept as it is' },
                          //: Where the server has the model. Chosen before the voiceless copy
                          //: exists, it is made then, and the original is muted under each
                          //: line until it is there. Kept while chosen.
                          ...(s.separates ||
                          Object.keys(s.backgrounds).length > 0 ||
                          s.dubAudio.original === 'background'
                            ? [{ value: 'background', label: 'Voices removed, music kept' }]
                            : []),
                          { value: 'under', label: 'Muted under the voice' },
                          { value: 'off', label: 'Muted throughout' },
                        ],
                      },
                    ]}
                    onChange={(v) =>
                      s.setDubAudio({
                        ...s.dubAudio,
                        original:
                          v === 'off' ? 'off' : v === 'background' ? 'background' : v === 'under' ? 'under' : 'kept',
                      })
                    }
                  />
                </div>
                <label className="ed-dubmix-fade" data-off={s.dubAudio.original !== 'under' || undefined}>
                  <input
                    type="checkbox"
                    checked={s.dubAudio.fade}
                    //: Nothing fades with the voices taken out: nothing is muted under a line.
                    disabled={s.dubAudio.original !== 'under'}
                    onChange={(e) => s.setDubAudio({ ...s.dubAudio, fade: e.target.checked })}
                  />
                  Fade around each line
                </label>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}
      {/* The creator's own voice, on a subtitled video or a dub — whose voice goes down
          under it with the video's sound. Not on a narration, which is its voice throughout. */}
      {!narrating ? (
        <VoiceOverPanel
          pieces={s.dubAudio.voiceovers}
          floor={s.dubAudio.under_voiceover}
          adding={s.addingVoiceOver}
          language={s.planLanguage}
          voiceId={s.voiceId}
          saying={s.sayingVoiceOver}
          playhead={playhead}
          onAdd={(file, at) => void s.addVoiceOver(file, at)}
          onSay={s.sayVoiceOver}
          onChange={(voiceovers) => s.setDubAudio({ ...s.dubAudio, voiceovers })}
          onFloor={(under_voiceover) => s.setDubAudio({ ...s.dubAudio, under_voiceover })}
          onSeek={onSeek}
        />
      ) : null}
      {/* Music on any lane: under a voice, or under the video's own sound. */}
      <MusicPanel
        music={s.dubAudio.music}
        problem={musicProblem}
        adding={s.addingMusic}
        voiced={voiced}
        //: Never rejects: a failed upload is said in a toast by `addMusic` itself.
        onAdd={(file) => void s.addMusic(file)}
        onChange={(music) => s.setDubAudio({ ...s.dubAudio, music })}
        onPlace={onPlaceMusic}
      />
    </>
  )
}

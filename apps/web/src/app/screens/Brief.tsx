/**
 * Step 2 — give the task what it needs.
 *
 * Two states of one screen, in the order they happen.
 *
 * **Before there is a plan** it collects the input. It can word the question properly because
 * the task is already chosen: "Drop the video you want subtitled", not "Paste a link, write an
 * idea, or drop a file". That is the whole reason the box is here and not on Start.
 *
 * **Once there is a plan** it states the outcome in one sentence and what it will cost, and
 * asks the creator to confirm — which is exactly what `design-brief.md` puts at this step:
 * "The system proposes an outcome in one plain sentence… Show the estimated credit cost here,
 * before anything runs."
 */
import { type DragEvent, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { assetUrl } from '../../api/client'
import type { LanguageOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import {
  useCreateProject,
  useLanguages,
  useProjects,
  useQuote,
  useRecipes,
  useTariff,
  useUpload,
} from '../../api/queries'
import { RECIPES } from '../data'
import { RECIPE_ART } from '../RecipeArt'
import { ago } from '../time'
import type { Studio } from '../live'
import { useFindReplace } from '../FindReplace'
import { HeaderPipeline, STAGES, type StageState } from '../Pipeline'
import { View } from '../Shell'
import {
  IconCheck,
  IconClose,
  IconCoin,
  IconPaperclip,
  IconSpark,
  IconType,
  IconFilm,
  IconUpload,
} from '../icons'
import { SubtitlesMenu } from '../SubtitlesMenu'
import { LaneList, startLane } from './Start'

export function Brief({ s, onNext }: { s: Studio; onNext: () => void }) {
  const spec = RECIPES.find((r) => r.id === s.recipe) ?? RECIPES.find((r) => r.id === 'explainer')!
  const planned = s.scenes.length > 0

  return planned ? <Confirm s={s} onNext={onNext} /> : <Ask s={s} spec={spec} />
}

/**
 * What each task will actually accept, which is not the same question as what it asks for.
 *
 * This has to agree with the server or the creator meets a 400 they could not have predicted.
 * The three generating lanes take an optional *picture* to build every frame around; they
 * refuse footage, because generating a video from a video is not what they do. The two
 * source lanes require footage and nothing else. The file picker's `accept` is set from the
 * same row, so the file browser never offers a file the server would reject.
 */
type Takes = {
  required: boolean
  accept: string
  invite: string
  hint: string
  /**
   * Whether the text box holds the script rather than a name.
   *
   * Narrate is the first lane that needs a file *and* words: the footage is a bed and the
   * script is the content, so both are required and the box that is an optional title
   * everywhere else is the point of the screen here.
   */
  script?: boolean
}

const PICTURE: Takes = {
  required: false,
  accept: 'image/*',
  invite: 'Add a picture',
  hint: 'Optional — a still to build the look around.',
}

const TAKES: Record<string, Takes> = {
  explainer: PICTURE,
  clip_long_video: {
    required: true,
    accept: 'video/*',
    invite: 'Choose your video',
    hint: 'The long video you want cut down.',
  },
  subtitle_only: {
    required: true,
    accept: 'video/*',
    invite: 'Choose your video',
    hint: 'The video you want subtitled.',
  },
  // A dub is a finished video with a different voice on it, so it asks for the same thing
  // Subtitle asks for and in the same two ways. What it does with the words is the only
  // difference: they are spoken rather than drawn.
  dub: {
    required: true,
    accept: 'video/*',
    invite: 'Choose your video',
    hint: 'The video you want dubbed.',
  },
  //: Asked for exactly as a dub is: what changes is that the words are written, not heard.
  recap: {
    required: true,
    accept: 'video/*',
    invite: 'Choose your video',
    hint: 'The video you want recapped, start to finish.',
  },
  narrate: {
    required: true,
    accept: 'image/*,video/*',
    invite: 'Add pictures',
    hint: 'Optional — pictures or clips, matched to your lines. Without them, your words go on a styled background.',
    script: true,
  },
}

/** Before there is a plan: collect what this task needs. */
function Ask({ s, spec }: { s: Studio; spec: (typeof RECIPES)[number] }) {
  // Opened from the Studio home's "Next episode": start with the follow-up line already in,
  // exactly as picking that video from the row below would have written it.
  const [text, setText] = useState(() => (s.followOn ? followUp(s.followOn, '') : ''))
  const { followOn, setFollowOn } = s
  useEffect(() => {
    if (followOn) setFollowOn(null) // used once; a later brief starts empty
  }, [followOn, setFollowOn])
  const [file, setFile] = useState<File | null>(null)
  /*
   * The pictures a narrated video is cut from, in the order they were picked.
   *
   * A list because this lane is a sequence rather than a backdrop — real faceless video
   * changes visual every few seconds, so a three-minute script wants dozens. They cycle if
   * there are fewer than there are lines, which reads as a motif rather than a gap.
   */
  const [shots, setShots] = useState<File[]>([])
  const [words, setWords] = useState<File | null>(null)
  const [over, setOver] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const wordPicker = useRef<HTMLInputElement>(null)

  const upload = useUpload()
  const create = useCreateProject()
  const recipes = useRecipes()
  const langs = useLanguages()
  const working = upload.isPending || create.isPending
  const takes = TAKES[spec.id] ?? PICTURE
  //: Asked for, never kept. A second copy of the stage list lived in `data.ts` and went stale
  //: without anything failing: three of the five were wrong, so Voice over drew a three-step
  //: pipeline for work that actually runs five.
  const stages = recipes.data?.find((r) => r.id === spec.id)?.stages ?? []

  /*
   * Languages: what was said, and what comes out.
   *
   * Only the two lanes that read an existing video have a *spoken* language — the other three
   * write their own script, so there is nothing to translate from. Both default to the
   * channel's language, which is the answer for everyone who is not translating.
   */
  //: Which of the two requests is in flight. Not a progress percentage — see `progress`.
  const [phase, setPhase] = useState<'idle' | 'sending' | 'working'>('idle')
  const projects = useProjects()
  /*
   * What was spoken defaults to "work it out", not to the channel's language.
   *
   * The creator knows what they want *out*; what went *in* is a property of the file they are
   * uploading, and they may not know it — or it may be two languages, which naming one cannot
   * express. Defaulting to English quietly forced every Japanese video through an English
   * decode unless someone thought to change it.
   */
  const [spoken, setSpoken] = useState(AUTO)
  const [into, setInto] = useState(s.language)
  //: Recap only: whose voice tells it.
  const [narrator, setNarrator] = useState<'third' | 'first'>('third')
  //: No speech engine on this server, so the words have to come from a file. Known before the
  //: creator uploads anything, which is the whole point of asking — the alternative is
  //: letting them wait through an upload for a 422 the screen could have predicted.
  const deaf = langs.data?.every((l) => !l.can_listen) ?? false
  const needsWords = takes.required && deaf
  /**
   * A video already uploaded, chosen instead of a new one.
   *
   * Deduplicated by asset: the same file subtitled twice is two projects and one video, and a
   * picker that offered it twice would be listing our rows rather than their footage.
   */
  const [reused, setReused] = useState<Reusable | null>(null)
  //: Whether the "from your videos" picker is open. A sheet rather than a row of chips: a
  //: creator with a thousand videos cannot pick from six of them.
  const [browsing, setBrowsing] = useState(false)
  const mine = useMemo<Reusable[]>(() => {
    const seen = new Set<string>()
    const out: Reusable[] = []
    for (const p of projects.data ?? []) {
      const id = p.source_asset_id
      if (!id || seen.has(id)) continue
      seen.add(id)
      out.push({
        assetId: id,
        title: p.title || 'Untitled',
        length: p.source_duration_ms ? clock(p.source_duration_ms) : 'video',
      })
    }
    return out
  }, [projects.data])

  //: A video already uploaded counts as the file, because to the creator it is one.
  const hasVideo = Boolean(file) || Boolean(reused)
  const scripted = Boolean(takes.script)

  //: Narrate needs only its script: pictures are matched to the lines when given, and a
  //: styled background stands in when not.
  //: What pressing the button will cost, before it is pressed — from the file's own length,
  //: read here, and the server's price list. A range when the language is still to be heard.
  const tariff = useTariff()
  const length = useFileLength(file)
  const price = useMemo(() => {
    const t = tariff.data
    if (!t) return null
    const over = (ms: number) => Math.max(0, Math.ceil((ms - t.included_minutes * 60_000) / 60_000))
    let sure = 0
    let maybe = 0
    if (spec.id === 'narrate') sure += t.write_script
    if (takes.required && !scripted && file && length !== null) {
      if (!words) sure += over(length) * t.listen_per_minute
      if (spec.id === 'clip_long_video') sure += t.find_moments
      if (spec.id === 'recap') {
        //: Written in its own language, so never translated; charged from the first minute.
        sure += Math.max(1, Math.ceil(length / 60_000)) * t.recap_per_minute
      } else {
        const translating = over(length) * t.translate_per_minute
        if (spoken === AUTO) maybe += translating
        else if (spoken !== into) sure += translating
      }
    }
    return { sure, maybe }
  }, [tariff.data, spec.id, takes.required, scripted, file, length, words, spoken, into])
  //: The estimate in words, a range when the language is still to be heard. Empty when there
  //: is nothing to charge or not enough known to say.
  const credits =
    price && (price.sure || price.maybe)
      ? price.maybe
        ? `${price.sure}–${price.sure + price.maybe} credits`
        : `${price.sure} credits`
      : ''
  /*
   * The line beside the button: what pressing it costs, or why that is not known yet.
   *
   * A video already uploaded has no length on this device, and a file not yet chosen has none
   * at all, so those say what the price will follow rather than showing a number that is not.
   */
  const priceLine = credits
    ? `About ${credits} for this step`
    : price && file && length !== null
      ? 'Nothing to pay for this step'
      : spec.id === 'explainer'
        ? 'Planning is free'
        : takes.required && !scripted
          ? 'Priced from the length of your video'
          : ''

  /*
   * Changing task with the form half filled.
   *
   * What was given is kept where the new task can use it — a video picked for Subtitle is the
   * same video for Dub — and dropped where the server would refuse it: footage on a lane that
   * generates its pictures, a subtitle file on one that writes its own words. Sending either
   * would be a 400 the creator could not have seen coming from a form that still showed it.
   */
  const switchTo = (id: string) => {
    const next = TAKES[id] ?? PICTURE
    if (next.script && file) {
      //: Narrate takes pictures and clips as a sequence, so the one file becomes the first.
      if (accepts(file, next.accept)) setShots((was) => [file, ...was])
      setFile(null)
    } else if (file && !accepts(file, next.accept)) {
      setFile(null)
    }
    if (picker.current) picker.current.value = ''
    if (!next.required || next.script) {
      setWords(null)
      if (wordPicker.current) wordPicker.current.value = ''
    }
    if (!next.script) setShots([])
    if (!next.required) setReused(null)
    //: The box means something else on the other side — a name, a script, an idea — so what
    //: was typed for one is not carried into another, where it would become the wrong thing.
    if (boxFor(next) !== boxFor(takes)) setText('')
    setFailed(null)
    startLane(s, id)
  }

  const ready = takes.required
    ? scripted
      ? Boolean(text.trim())
      : hasVideo && (!needsWords || Boolean(words))
    : Boolean(text.trim() || file)
  //: What is still missing, in the order it is asked for.
  const waiting =
    !hasVideo && !scripted
      ? (WAITING[spec.id] ?? 'Add something')
      : scripted && !text.trim()
        ? 'Write the script'
        : needsWords && !words
          ? 'Add the subtitles or script'
          : (WAITING[spec.id] ?? 'Add something')

  /**
   * How far along, from what the browser can actually see.
   *
   * Creation is one POST that transcribes, translates and plans before it answers, so the
   * client cannot observe the boundaries between those. Rather than animate a guess, this
   * reports only what it knows: the upload is a separate request, and everything after it is
   * the first server stage — which for the lanes that start from a file is listening, and is
   * where nearly all of the wait goes.
   *
   * The honest cost is that the last second or two still says "listening" while the server is
   * really translating. The dishonest alternative is a timer pretending to be progress.
   */
  const progress = useMemo<Partial<Record<string, StageState>>>(() => {
    if (phase === 'idle') return {}
    const first = stages[0]
    if (phase === 'sending') return first ? { [first]: 'now' } : {}
    const rest = stages.find((id) => id !== first)
    return {
      ...(first ? { [first]: 'done' as StageState } : {}),
      ...(rest ? { [rest]: 'now' as StageState } : {}),
    }
  }, [phase, stages])

  const attach = (picked: File | null | undefined) => {
    if (!picked) return
    setFile(picked)
    setFailed(null)
  }

  const make = async () => {
    if (!ready) return
    setFailed(null)
    setPhase('sending')
    try {
      //: Nothing to send when the video is already here — that is the whole point of the
      //: picker, and re-uploading it would be the slowest step in the product done twice.
      const source = file ? await upload.mutateAsync(file) : null
      //: Uploaded in order, because the order is the edit: picture one plays under line one.
      const pool: string[] = []
      for (const shot of shots) pool.push((await upload.mutateAsync(shot)).asset_id)
      const script = words ? await upload.mutateAsync(words) : null
      setPhase('working')
      const plan = await create.mutateAsync({
        brief: text.trim() || file?.name || 'Untitled',
        /*
         * The name, sent as a name.
         *
         * On a lane that starts from a file the box asks what to call it, not what it is
         * about — and the answer used to travel as the brief, become the project's title, and
         * then be overwritten by the plan's. On a subtitle track the plan's title is that
         * video's first caption, so typing a name did nothing and the header showed a line of
         * the transcript instead.
         */
        title: takes.required && !scripted && text.trim() ? text.trim().slice(0, 80) : null,
        recipe: spec.id,
        language: takes.required ? into : s.language,
        source_language: takes.required && !scripted ? spoken : null,
        ...(spec.id === 'recap' ? { narrator } : {}),
        source_asset_id: source?.asset_id ?? reused?.assetId ?? null,
        source_asset_ids: pool.length ? pool : reused ? [reused.assetId] : [],
        transcript_asset_id: script?.asset_id ?? null,
      })
      s.setProjectId(plan.project_id)
      //: A clip has nothing to confirm here: what was found is the moments, and they are
      //: chosen on their own screen. Showing one moment's lines first, before the creator has
      //: seen that there were others, read as "this is your clip" — a decision not yet made.
      if (spec.id === 'clip_long_video') s.go('clips')
    } catch (err) {
      // The server's own words. It knows which task wanted what.
      setFailed(messageOf(err, 'That did not work. Try again.'))
      setPhase('idle')
    }
  }

  /*
   * The whole card takes a dropped file, not a target inside it.
   *
   * Aiming a drag at a box is the hard part of dragging, and the card is the thing that is
   * visibly asking for the file. On Narrate a drop adds to the pictures, in the order dropped.
   */
  const drop = {
    onDragOver: (e: DragEvent) => {
      e.preventDefault()
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: DragEvent) => {
      e.preventDefault()
      setOver(false)
      const dropped = Array.from(e.dataTransfer.files ?? [])
      if (scripted) {
        setShots((was) => [...was, ...dropped.filter((f) => accepts(f, takes.accept))])
        setFailed(null)
      } else {
        attach(dropped[0])
      }
    },
  }

  if (phase !== 'idle') {
    return (
      <View>
        <Working
          spec={spec}
          stages={stages}
          progress={progress}
          phase={phase}
          file={file}
          shots={shots}
          reused={reused}
          sent={upload.progress}
          credits={credits}
        />
      </View>
    )
  }

  return (
    <View>
      {/*
       * The list of tasks beside the form, as one screen.
       *
       * The list is what was pressed on Start, still there with the choice marked, so this is
       * visibly a continuation of that choice rather than a form that appeared from nowhere —
       * and changing task is one press on it rather than a trip back.
       */}
      <div className="st-new" data-form>
        <section className="st-pick" aria-label="What are we making">
          <div className="st-title">
            <h1 className="big">What are we making?</h1>
            <p className="lede">Pick one. Only what it needs is asked next.</p>
          </div>
          <LaneList chosen={spec.id} onPick={switchTo} />
        </section>

        <section className="card st-form" data-over={over} aria-label={spec.name} {...drop}>
          <div className="st-form-head">
            <h2>{TITLES[spec.id] ?? 'What is it about?'}</h2>
            <p>{LEDES[spec.id] ?? spec.blurb}</p>
          </div>

          {/*
           * File-first tasks lead with the file, because the file is the entire input.
           *
           * Two ways in. Upload is the first time; picking one you have is the second and third,
           * and the same footage is wanted more than once more often than not — subtitle it,
           * then cut it. So the library sits right under the drop zone, not behind a menu.
           */}
          {takes.required && !scripted && !file && !reused ? (
            <div className="st-source">
              <button type="button" className="st-drop" onClick={() => picker.current?.click()}>
                <IconUpload size={26} />
                <b>Drop your video here</b>
                <small>
                  or <span>browse</span> · {takes.hint}
                </small>
              </button>
              {mine.length ? (
                <button type="button" className="btn sm" onClick={() => setBrowsing(true)}>
                  <IconFilm size={16} />
                  From your videos · {mine.length} uploaded
                </button>
              ) : null}
            </div>
          ) : null}

          {browsing ? (
            <Library
              videos={mine}
              onPick={(v) => {
                setReused(v)
                setBrowsing(false)
                setFailed(null)
              }}
              onClose={() => setBrowsing(false)}
            />
          ) : null}

          {/* One already uploaded, chosen instead of a new file. */}
          {reused && !file ? (
            <div className="attached">
              <span className="thumb thumb-none">
                <IconFilm size={18} />
              </span>
              <span className="attached-what">
                <b>{reused.title}</b>
                <span>Already uploaded · {reused.length}</span>
              </span>
              <button
                className="iconbtn"
                aria-label="Choose a different video"
                title="Choose a different video"
                onClick={() => setReused(null)}
              >
                <IconClose size={17} />
              </button>
            </div>
          ) : null}

          {file ? (
            <div className="attached">
              {/* The file itself, not its name in a chip. Seeing the frame you dropped is the
                  only way to know you dropped the right one. */}
              <Thumb file={file} />
              <span className="attached-what">
                <b>{file.name}</b>
                <span>
                  {describe(file)}
                  {length !== null ? ` · ${clock(length)}` : ''}
                </span>
              </span>
              <button
                className="iconbtn"
                aria-label={`Remove ${file.name}`}
                title="Remove"
                onClick={() => {
                  setFile(null)
                  setFailed(null)
                  if (picker.current) picker.current.value = ''
                }}
              >
                <IconClose size={17} />
              </button>
            </div>
          ) : null}

          {/*
           * The one box. What it holds depends on the task: a name on the lanes that start from
           * a file, the script on Narrate, the idea on Generate — so its label says which.
           */}
          <label className="field st-field">
            <span>
              {takes.required && !scripted
                ? 'Name · optional'
                : scripted
                  ? 'Script · read word for word'
                  : 'Describe it'}
              {scripted && text.trim() ? (
                <small>
                  {text.trim().split(/\s+/).length}{' '}
                  {text.trim().split(/\s+/).length === 1 ? 'word' : 'words'}
                </small>
              ) : null}
            </span>
            {takes.required && !scripted ? (
              <input
                value={text}
                placeholder="Give it a name"
                onChange={(e) => setText(e.target.value)}
              />
            ) : (
              <textarea
                autoFocus
                rows={scripted ? 8 : 4}
                placeholder={ASKS[spec.id] ?? 'Tell me about it…'}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            )}
          </label>

          {/*
           * The pictures, as a strip under the script.
           *
           * Shown rather than counted: the order is the edit — picture one plays under line one
           * — so it has to be visible. A number ("3 files") tells the creator nothing about what
           * their video will look like.
           */}
          {scripted && shots.length ? (
            <div className="shots" role="list">
              {shots.map((shot, i) => (
                <span className="shot" role="listitem" key={`${shot.name}-${i}`}>
                  <b>{i + 1}</b>
                  <small>{shot.name}</small>
                  <button
                    className="shot-drop"
                    aria-label={`Remove ${shot.name}`}
                    onClick={() => setShots((was) => was.filter((_, at) => at !== i))}
                  >
                    <IconClose size={13} />
                  </button>
                </span>
              ))}
            </div>
          ) : null}

          {/* Attaching is a control under the box, not a panel of its own. */}
          {scripted ? (
            <div className="st-attach">
              <button type="button" className="btn sm" onClick={() => picker.current?.click()}>
                <IconPaperclip size={16} />
                {shots.length ? 'Add more pictures' : takes.invite}
              </button>
              {mine.length ? (
                <button type="button" className="btn sm quiet" onClick={() => setBrowsing(true)}>
                  <IconFilm size={16} />
                  From your videos
                </button>
              ) : null}
              <small>
                {shots.length
                  ? `${shots.length} ${shots.length === 1 ? 'picture' : 'pictures'} · one shows per line, repeating if the script is longer`
                  : takes.hint}
              </small>
            </div>
          ) : takes.required ? null : (
            <div className="st-attach">
              <button
                type="button"
                className="btn sm"
                onClick={() => picker.current?.click()}
                disabled={Boolean(file)}
              >
                <IconPaperclip size={16} />
                {takes.invite}
              </button>
              <small>{takes.hint}</small>
            </div>
          )}

          {/*
           * Spoken in → what comes out.
           *
           * One row, because they are one decision: leave it alone and you get the language of
           * the video, which is what almost everyone wants. Change the right-hand one and it
           * becomes a translation — the feature, stated as a choice rather than hidden behind a
           * "translate" toggle nobody would find.
           *
           * Not on Narrate: the creator answered it by typing. Burmese is Burmese by codepoint,
           * and the server reads the language off the script itself.
           */}
          {takes.required && !scripted && langs.data ? (
            <div className="langs st-langs">
              <Pick
                label="Spoken in"
                value={spoken}
                options={langs.data}
                common={(l) => l.common_source ?? false}
                onChange={(code) => setSpoken(code)}
                auto
              />
              <Pick
                label={
                  spec.id === 'dub'
                    ? 'Dub into'
                    : spec.id === 'recap'
                      ? 'Recap spoken in'
                      : spec.id === 'clip_long_video'
                        ? 'Captions in'
                        : 'Subtitles in'
                }
                value={into}
                options={langs.data.filter((l) => l.can_render)}
                common={(l) => l.common_target ?? false}
                onChange={(code) => setInto(code)}
              />
            </div>
          ) : null}

          {/*
           * Who tells a recap. A storyteller by default — the voice of recap channels — or the
           * main character, which turns the same story into a confession. Two cards rather than
           * a menu, because the example line under each is what makes the choice.
           */}
          {spec.id === 'recap' ? (
            <div className="st-told">
              <span className="st-told-label" id="told-as">
                Told as
              </span>
              <div className="st-told-row" role="radiogroup" aria-labelledby="told-as">
                {TELLERS.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    role="radio"
                    aria-checked={narrator === t.id}
                    className="st-teller"
                    onClick={() => setNarrator(t.id)}
                  >
                    <b>{t.name}</b>
                    <small>{t.hint}</small>
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          {/*
           * The words, if the creator already has them.
           *
           * Not "advanced": on a server with no speech engine this is the *only* way these lanes
           * work, and the creator almost certainly has the file — every download of a lecture,
           * a podcast or an episode comes with one. Reading it is also exact where listening is
           * a guess, so it stays the better path even once an engine exists.
           */}
          {takes.required && !scripted ? (
            <div
              className="composer-words st-words-file"
              data-has={Boolean(words)}
              data-needed={deaf}
            >
              {words ? (
                <>
                  <span className="composer-words-what">
                    <b>{words.name}</b>
                    <span>{deaf ? 'These words will be used' : 'Used instead of listening'}</span>
                  </span>
                  <button
                    className="iconbtn"
                    aria-label={`Remove ${words.name}`}
                    title="Remove"
                    onClick={() => {
                      setWords(null)
                      setFailed(null)
                      if (wordPicker.current) wordPicker.current.value = ''
                    }}
                  >
                    <IconClose size={17} />
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="composer-attach"
                    onClick={() => wordPicker.current?.click()}
                  >
                    <IconType size={16} />I have the subtitles or a script
                  </button>
                  <small>
                    {deaf
                      ? 'Needed — this server cannot listen to speech yet. .srt, .vtt or .txt.'
                      : 'Optional — .srt, .vtt or .txt, used instead of listening. Exact, where listening is a guess.'}
                  </small>
                </>
              )}
              <input
                ref={wordPicker}
                type="file"
                hidden
                accept=".srt,.vtt,.txt,text/plain"
                onChange={(e) => {
                  setWords(e.target.files?.[0] ?? null)
                  setFailed(null)
                }}
              />
            </div>
          ) : null}

          {/* What Generate costs is decided later, scene by scene — said here, from the price
              list, so the free first step does not read as a free video. */}
          {spec.id === 'explainer' && tariff.data ? (
            <p className="st-note">
              A draft of the whole storyboard is {tariff.data.draft} credits once you approve the
              plan, and you finish only the scenes you pick — from {tariff.data.scene_finish}{' '}
              credits a scene.
            </p>
          ) : null}

          {/*
           * Carry on from something already made.
           *
           * `design-brief.md` calls series memory the thing that should "feel automatic, not
           * configured" — episode two inheriting the voice, palette and caption style of
           * episode one. The identity kit already does that half, because it lives on the
           * channel. What was missing was any way to say *this one follows that one*.
           *
           * Generating a video is the only task a sequel means anything for. Subtitling or
           * clipping a file has no previous episode — the video is the video.
           */}
          {spec.id === 'explainer' ? (
            <Series picked={sequelOf(text)} onPick={(title) => setText(followUp(title, text))} />
          ) : null}

          {failed ? (
            <p className="fineprint" data-bad role="alert">
              {failed}
            </p>
          ) : null}

          <div className="st-form-foot">
            <span className="st-price">
              {credits ? <IconCoin size={14} /> : null}
              {priceLine}
            </span>
            <button
              className="btn primary"
              onClick={() => void make()}
              disabled={!ready || working}
            >
              {ready ? 'Continue' : waiting}
            </button>
          </div>

          <input
            ref={picker}
            type="file"
            hidden
            multiple={scripted}
            accept={takes.accept}
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? [])
              if (scripted) {
                //: Appended, not replaced. Choosing pictures is a thing people do in several
                //: goes — a few from one folder, a few from another — and a picker that
                //: forgets the first batch makes them start over.
                setShots((was) => [...was, ...picked])
                setFailed(null)
              } else {
                attach(picked[0])
              }
              if (picker.current) picker.current.value = ''
            }}
          />
        </section>
      </div>
    </View>
  )
}

/**
 * While the first request runs: the upload, then the server's first stages.
 *
 * Creation is one request that listens, translates and plans before it answers, so this can
 * only show what the browser can see — the upload as bytes, then the server's stages as the
 * order it sends them, with the first marked done and the next one running. Each stage says
 * in a few words what it is for; the ones after the check say when they happen, so a list of
 * five does not read as five things the creator is waiting on now.
 *
 * It does not say the tab can be closed. This first step finishes inside the request that
 * started it, so closing the tab here is the one moment in the product where work could be
 * lost. Once the words are back the video is kept, and from then on it can.
 */
function Working({
  spec,
  stages,
  progress,
  phase,
  file,
  shots,
  reused,
  sent,
  credits,
}: {
  spec: (typeof RECIPES)[number]
  stages: readonly string[]
  progress: Partial<Record<string, StageState>>
  phase: 'sending' | 'working'
  file: File | null
  shots: File[]
  reused: Reusable | null
  sent: { sent: number; total: number } | null | undefined
  credits: string
}) {
  const says = WORKING[spec.id] ?? WORKING.explainer!
  const shown = file ?? shots[0] ?? null
  const uploading = phase === 'sending' && sent

  return (
    <div className="st-work" data-still={Boolean(shown || reused)}>
      {shown || reused ? (
        <div className="st-work-still">
          {shown ? <Thumb file={shown} /> : <span className="thumb thumb-none" />}
          <span className="st-work-file">
            <b>
              {file
                ? file.name
                : shots.length
                  ? `${shots.length} ${shots.length === 1 ? 'picture' : 'pictures'}`
                  : reused!.title}
            </b>
            {uploading ? (
              <UploadBar sent={sent.sent} total={sent.total} />
            ) : (
              <>
                <i className="st-work-bar" data-done={phase === 'working' || !shown} />
                <small>
                  {phase === 'working' || !shown
                    ? reused && !file
                      ? `Already uploaded · ${reused.length}`
                      : `Uploaded · ${describe(shown!).split(' · ')[1]}`
                    : 'Getting ready to upload…'}
                </small>
              </>
            )}
          </span>
        </div>
      ) : null}

      <div className="st-work-main">
        <div className="st-title">
          <div className="kicker">{spec.name}</div>
          <h1 className="big">{says.head}</h1>
          <p className="lede">{says.lede}</p>
        </div>

        {stages.length ? (
          <ol className="card st-stages" aria-label="Progress">
            {stages.map((id) => {
              const at = progress[id] ?? 'todo'
              const [name, note] = STAGE_WORDS[id] ?? [stageLabel(id), '']
              return (
                <li key={id} className="st-stage" data-state={at}>
                  <span className="st-stage-mark" aria-hidden="true">
                    {at === 'done' ? <IconCheck size={13} /> : null}
                  </span>
                  <span className="st-stage-what">
                    <b>{name}</b>
                    {note ? <small>{note}</small> : null}
                  </span>
                  <span className="st-stage-when">
                    {at === 'done' ? 'done' : at === 'now' ? <Since key={id} /> : ''}
                  </span>
                  <span className="sr-only">
                    {at === 'done' ? 'Done' : at === 'now' ? 'Running now' : 'Waiting'}
                  </span>
                </li>
              )
            })}
          </ol>
        ) : null}

        <div className="st-work-note">
          <span className="st-held">
            <i />
            {credits
              ? `About ${credits}, taken only once this step has worked`
              : 'Nothing to pay for this step'}
          </span>
          <span>
            {phase === 'sending'
              ? 'Keep this tab open while it uploads.'
              : 'Keep this tab open until the words are ready. After that your video is kept, and you can close it any time.'}
          </span>
        </div>
      </div>
    </div>
  )
}

/** A readable name for a stage this screen has no words for. */
function stageLabel(id: string): string {
  return STAGES.find((x) => x.id === id)?.label ?? id.charAt(0).toUpperCase() + id.slice(1)
}

/**
 * Time on the running stage, counted rather than predicted.
 *
 * Not an estimate of what is left: the server does not say, and a guess that runs out before
 * the work does is worse than a clock. Seeing it move is the point — it says the page is alive.
 */
function Since() {
  const [began] = useState(() => Date.now())
  const [now, setNow] = useState(began)
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [])
  return <>{clock(now - began)}</>
}

/** What each server stage is, for the list on the working screen. */
const STAGE_WORDS: Record<string, [string, string]> = {
  ingest: ['Taking in your video', 'Reading its length, sound and picture'],
  transcribe: ['Listening', 'Writing down every word, with its time'],
  analyze: ['Reading it through', 'Finding what matters in what was said'],
  plan: ['Planning', 'Splitting it into scenes'],
  generate: ['Pictures', 'Drawn once you approve the plan'],
  captions: ['The words', 'Timed into lines, translated if asked'],
  voice: ['The voice', 'Spoken once you have checked the words'],
  compose: ['The video', 'Put together when you export'],
}

/** The working screen's heading, by task. */
const WORKING: Record<string, { head: string; lede: string }> = {
  subtitle_only: {
    head: 'Listening to every word',
    lede: 'Lumina writes down what is said and times each line. You check it next.',
  },
  dub: {
    head: 'Listening, then translating',
    lede: 'The words come first. Nothing is voiced until you have read them.',
  },
  recap: {
    head: 'Following the story',
    lede: 'Lumina writes a recap from what is said. You read and fix it before it is spoken.',
  },
  clip_long_video: {
    head: 'Finding the moments',
    lede: 'Lumina listens to the whole video for the parts worth posting. You choose which.',
  },
  narrate: {
    head: 'Reading your script',
    lede: 'Each line becomes a scene, read word for word, with your pictures under it.',
  },
  explainer: {
    head: 'Writing the plan',
    lede: 'The script and the scenes come first. Nothing is drawn until you approve them.',
  },
}

/** Recap's two narrators, with the line that shows the difference. */
const TELLERS: { id: 'third' | 'first'; name: string; hint: string }[] = [
  { id: 'third', name: 'A storyteller', hint: 'Third person — “then he finds the letter”' },
  { id: 'first', name: 'The main character', hint: 'First person — “then I find the letter”' },
]

/** What the one text box holds on a task. */
function boxFor(t: Takes): 'name' | 'script' | 'idea' {
  return t.script ? 'script' : t.required ? 'name' : 'idea'
}

/** Whether a file is one the picker's `accept` would have offered. */
function accepts(file: File, accept: string): boolean {
  return accept
    .split(',')
    .some((a) => (a.endsWith('/*') ? file.type.startsWith(a.slice(0, -1)) : file.type === a))
}

/**
 * One language, chosen from what this server can actually do.
 *
 * A native `<select>` rather than a custom menu: it is one of the few controls a phone gives
 * a genuinely better version of, it is reachable by keyboard and screen reader with no work,
 * and it renders each language's own script without any font handling here.
 */
function Pick({
  label,
  value,
  options,
  common,
  onChange,
  auto,
}: {
  label: string
  value: string
  options: LanguageOut[]
  /** Which of them belong at the top for *this* side of the arrow. */
  common: (l: LanguageOut) => boolean
  onChange: (code: string) => void
  /**
   * Offer "work it out from the audio" above the list.
   *
   * Only ever on the spoken side: a video is in whatever language it is in, and the creator
   * may not know — or it may be in two, which is the case naming one cannot express. What
   * comes *out* is always a decision, so the target side never offers this.
   */
  auto?: boolean
}) {
  /*
   * Two groups, because the lists differ by side and the list is going to keep growing.
   * What people film in is not what they subtitle into — Chinese and Korean are common
   * sources and rare targets, Burmese and Thai the reverse — so one alphabetical list would
   * put the usual answer in a different arbitrary place on each side.
   *
   * Grouped rather than filtered: an unusual pair is still a pair somebody wants, and a
   * picker that hides it has decided for them.
   */
  const top = options.filter(common)
  const rest = options.filter((l) => !common(l))

  const name = (l: LanguageOut) =>
    // Its own name first: a Burmese creator is looking for မြန်မာ. The English name follows
    // for the creator picking a language they do not read.
    l.name === l.english ? l.name : `${l.name} · ${l.english}`

  return (
    <label className="lang">
      <span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {auto ? <option value={AUTO}>Detect it — including mixed</option> : null}
        {top.map((l) => (
          <option key={l.code} value={l.code}>
            {name(l)}
          </option>
        ))}
        {rest.length ? (
          <optgroup label="Also available">
            {rest.map((l) => (
              <option key={l.code} value={l.code}>
                {name(l)}
              </option>
            ))}
          </optgroup>
        ) : null}
      </select>
    </label>
  )
}

/** Once there is a plan: the outcome in one sentence, and what it costs. */
function Confirm({ s, onNext }: { s: Studio; onNext: () => void }) {
  const langs = useLanguages()
  /**
   * Whether the source column shows at all.
   *
   * Only on a translation: otherwise there is one text, and a column comparing it with itself
   * is furniture.
   */
  const compare = Boolean(s.sourceLanguage && s.sourceLanguage !== s.planLanguage)

  /**
   * Lines the creator has asked to read in English.
   *
   * Per line, not per file. Most of a track is already readable and only the odd line is in a
   * script they cannot read — this file is thirty-five English lines and six Japanese ones,
   * so a whole-file switch would translate English into English thirty-five times to help
   * with six. The tag at the start of each line is the control.
   */
  const [inEnglish, setInEnglish] = useState<ReadonlySet<string>>(() => new Set())
  //: Find and replace, folded away until asked for: most visits fix a line by hand.
  const [finding, setFinding] = useState(false)

  /*
   * Find and replace, as in the editor — this is the screen where a name the speech engine
   * got wrong is first seen, thirty times over. Against the words that will be burnt in: the
   * translation on a translated project, the line itself otherwise.
   */
  const findLines = useMemo(
    () =>
      s.scenes.map((scene) => ({
        id: scene.id,
        text: scene.translations?.[s.planLanguage] ?? scene.line,
      })),
    [s.scenes, s.planLanguage],
  )
  const finder = useFindReplace(findLines, s.editLines, {
    onGo: (id) =>
      document
        .querySelector(`.cue[data-scene="${id}"]`)
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' }),
  })
  const flip = (id: string) => {
    setInEnglish((was) => {
      const next = new Set(was)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
    //: Nothing stored yet, so ask — translated for reading, never burnt into the video.
    if (!s.scenes.some((x) => x.translations?.en)) s.readIn('en')
  }

  const spec = RECIPES.find((r) => r.id === s.recipe) ?? RECIPES.find((r) => r.id === 'explainer')!
  const quote = useQuote(s.projectId)
  //: The edit, when the footage has been trimmed, cut or joined — null when it is untouched.
  const seq = s.sequence
  const own = seq?.videos.find((v) => v.asset_id === s.sourceAssetId)
  const cutTo =
    seq &&
    !(
      seq.clips.length === 1 &&
      seq.clips[0]!.in_ms === 0 &&
      seq.clips[0]!.asset_id === s.sourceAssetId &&
      (own?.duration_ms ?? 0) <= seq.clips[0]!.out_ms
    )
      ? { clips: seq.clips.length, ms: seq.total_ms }
      : null
  /*
   * How long the result will be, from the server.
   *
   * Summing the scenes is right for every lane that lays them end to end and wrong for the
   * one that does not: subtitling returns the video whole, while its scenes cover only the
   * moments that carry a caption. The screen showed both numbers at once — "Subtitles for 60
   * seconds of video" above "2 scenes · 5s" — and neither explained the other.
   */
  const seconds = Math.round(
    (s.durationMs || s.scenes.reduce((n, x) => n + x.durationMs, 0)) / 1000,
  )

  const credits = quote.data?.credits ?? 0
  const lines = s.scenes.length
  //: Where each line starts in the video, when it is cut from one; the order otherwise.
  const timed = s.scenes.some((x) => x.sourceStartMs !== null)
  const spokenName = s.sourceLanguage ? nameOf(langs.data, s.sourceLanguage) : 'Original'
  const targetName = nameOf(langs.data, s.planLanguage)
  //: Matches are marked only while the search is open: a highlight from a search the creator
  //: has put away is a mark with no explanation.
  const marked = (id: string) =>
    finding ? (finder.current === id ? 'current' : finder.matches.has(id) || undefined) : undefined

  return (
    <View
      wide
      action={
        <>
          <div className="why">
            <span>Nothing has been made yet. Change it here if it is not what you meant.</span>
            <span className="stat-chip hot">
              <IconCoin size={14} />
              {credits}
            </span>
          </div>
          <button className="btn primary block" onClick={onNext}>
            <IconSpark size={19} />
            {NEXT[spec.id] ?? 'Show me a draft'}
          </button>
        </>
      }
    >
      {/* The same strip as the editor and the exported page, in the header where they have it. */}
      <HeaderPipeline s={s} />

      <div className="st-check">
        <div className="st-check-head">
          <div className="st-title">
            <div className="kicker">{spec.name}</div>
            <h1 className="big">{CHECK[spec.id] ?? 'Check the script'}</h1>
            {/* The outcome in one plain sentence, as the plan states it, then the facts. */}
            {s.summary ? <p className="lede">{s.summary}</p> : null}
            <p className="st-check-facts">
              {
                //: A clip is its moments, so it is always cut — the same summary as an edited
                //: Subtitle, rather than the scene count of a lane that makes its pictures.
                s.keepsWholeSource || (s.recipe === 'clip_long_video' && cutTo !== null)
                  ? cutTo !== null
                    ? //: Once it has been edited, "comes back whole" is no longer true.
                      `${lines} lines · cut to ${cutTo.clips} ${cutTo.clips === 1 ? 'clip' : 'clips'}, ${Math.round(cutTo.ms / 1000)}s · ${credits} credits`
                    : `${lines} lines over ${seconds}s · your video comes back whole · ${credits} credits`
                  : `${lines} scenes · ${seconds}s · ${credits} credits to make`
              }
            </p>
          </div>
          <div className="st-check-tools">
            <button
              type="button"
              className="btn sm"
              aria-expanded={finding}
              onClick={() => setFinding((was) => !was)}
            >
              <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <circle cx="7" cy="7" r="4.5" stroke="currentColor" strokeWidth="1.5" />
                <path
                  d="M10.5 10.5L14 14"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                />
              </svg>
              Find and replace
            </button>
            {/* The words as a file, from the page where they are checked. */}
            {s.projectId ? (
              <SubtitlesMenu
                projectId={s.projectId}
                title={s.project}
                languages={s.subtitleLanguages}
              />
            ) : null}
          </div>
        </div>

        {finding ? <div className="cues-find st-find">{finder.ui}</div> : null}

        {/*
         * Two columns, because this screen's job is comparison.
         *
         * Stacked, the eye travels down and back for every pair and the two languages read as
         * one paragraph in two scripts. Side by side they read as what they are: the same line,
         * twice. The left is what was heard and is not editable; the right is what will be
         * burnt in, and is.
         */}
        <div className="card st-lines">
          <ol className="cues" data-compare={compare}>
            <li className="cue cue-legend" aria-hidden="true">
              <span className="cue-n">{timed ? 'Time' : '#'}</span>
              {compare ? <span>Heard · {spokenName}</span> : null}
              <span>{compare ? `${targetName} · ${OUT[spec.id] ?? 'the line'}` : 'Line'}</span>
              <span className="cue-len">Length</span>
            </li>
            {s.scenes.map((scene, i) => {
              //: The caption itself, in the language it is for. Falls back to the scene's own
              //: line so a project that is not a translation reads normally.
              const target = scene.translations?.[s.planLanguage] ?? scene.line
              const flipped = inEnglish.has(scene.id)
              //: What it is checked against: as spoken, or in English if this line was flipped.
              const beside = flipped ? (scene.translations?.en ?? '') : scene.line
              //: Only a line that is not already English has anything to switch to.
              const canFlip = Boolean(scene.spokenLanguage && scene.spokenLanguage !== 'en')
              return (
                <li
                  className="cue"
                  key={scene.id}
                  data-scene={scene.id}
                  data-match={marked(scene.id)}
                >
                  <span className="cue-n">
                    {timed && scene.sourceStartMs !== null
                      ? at(scene.sourceStartMs)
                      : String(i + 1).padStart(2, '0')}
                  </span>
                  {compare ? (
                    <p
                      className="cue-ref"
                      lang={flipped ? 'en' : (scene.spokenLanguage ?? undefined)}
                    >
                      {/*
                       * The tag is the switch.
                       *
                       * It says which language this line is showing in, and pressing it swaps
                       * between as-spoken and English. Per line because that is where the need
                       * is — six lines here are Japanese and the other thirty-five are already
                       * readable.
                       */}
                      {canFlip ? (
                        <button
                          type="button"
                          className="cue-lang"
                          onClick={() => flip(scene.id)}
                          aria-pressed={flipped}
                          title={flipped ? 'Show it as spoken' : 'Show it in English'}
                        >
                          {flipped ? 'EN' : (scene.spokenLanguage ?? '').toUpperCase()}
                        </button>
                      ) : null}
                      {beside || <span className="muted">translating…</span>}
                    </p>
                  ) : null}
                  {/*
                   * Editable, because this is the screen where the mistake is first visible.
                   *
                   * A machine translation is a draft, and the creator is the only person who
                   * can tell that a line came out fluent and wrong. Saved on blur rather than
                   * per keystroke: one edit is one intention.
                   */}
                  <Editable
                    className="cue-target"
                    lang={s.planLanguage}
                    value={target}
                    onCommit={(text) => s.setCaptionText(scene.id, text)}
                  />
                  <span className="cue-len">{scene.time}</span>
                </li>
              )
            })}
          </ol>
        </div>
      </div>
    </View>
  )
}

/** A line's start in the video, to the tenth: `0:04.6`. */
function at(ms: number): string {
  const tenths = Math.floor(ms / 100)
  const s = Math.floor(tenths / 10)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}.${tenths % 10}`
}

/** The Words page's heading, by task. */
const CHECK: Record<string, string> = {
  subtitle_only: 'Check the words',
  dub: 'Check the words',
  narrate: 'Check the words',
  recap: 'Check the recap',
  clip_long_video: 'Check the words',
  explainer: 'Check the script',
}

/** What the right-hand column is, under its language. */
const OUT: Record<string, string> = {
  dub: 'what the voice says',
  recap: 'what the voice says',
  narrate: 'what the voice says',
  subtitle_only: 'what goes on screen',
  clip_long_video: 'what goes on screen',
}

/**
 * One caption, editable in place.
 *
 * A textarea that grows to fit rather than an input: captions wrap, and a box that scrolls a
 * two-line caption out of sight hides the thing being checked.
 *
 * Committed on blur and on Enter, abandoned on Escape — so a half-typed correction never
 * reaches the server, and one edit is one request rather than one per keystroke.
 */
function Editable({
  value,
  onCommit,
  className,
  lang,
}: {
  value: string
  onCommit: (text: string) => void
  className?: string
  lang?: string
}) {
  const [draft, setDraft] = useState(value)
  const box = useRef<HTMLTextAreaElement>(null)

  //: Follow the server when it changes underneath — a translation landing, or the same line
  //: edited on the other screen — but never while the creator is part way through typing.
  useEffect(() => {
    if (document.activeElement !== box.current) setDraft(value)
  }, [value])

  //: Height follows content, so a wrapped caption is fully visible while it is being fixed.
  useEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [draft])

  return (
    <textarea
      ref={box}
      className={className}
      lang={lang}
      rows={1}
      value={draft}
      spellCheck={false}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        const text = draft.trim()
        if (text && text !== value) onCommit(text)
        else setDraft(value)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          setDraft(value)
          box.current?.blur()
        }
        //: Enter commits; Shift+Enter is a line break the creator asked for.
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault()
          box.current?.blur()
        }
      }}
    />
  )
}

function nameOf(langs: LanguageOut[] | undefined, code: string): string {
  return langs?.find((l) => l.code === code)?.english ?? code
}

/**
 * "Work it out from the audio" — not a language, and deliberately not one.
 *
 * A file is not always in a single language: a Japanese video with an English song over it is
 * two, and naming either one mistranscribes the other. Must match `transcribe.AUTO` on the
 * server, which is where the decision actually lands.
 */
const AUTO = 'auto'

/**
 * Every video already uploaded, searchable.
 *
 * A sheet rather than a row of chips, because the row only works while the list is short: a
 * creator with a thousand videos cannot pick from the six most recent, and the one they want
 * is rarely the newest. Search over the name, which is the only thing they know it by.
 */
function Library({
  videos,
  onPick,
  onClose,
}: {
  videos: Reusable[]
  onPick: (v: Reusable) => void
  onClose: () => void
}) {
  const [find, setFind] = useState('')
  const hits = useMemo(() => {
    const needle = find.trim().toLowerCase()
    return needle ? videos.filter((v) => v.title.toLowerCase().includes(needle)) : videos
  }, [videos, find])

  /*
   * Rendered on the body, not where it is written.
   *
   * `.view` is `position: relative; z-index: 1`, which makes it a stacking context — so a
   * sheet rendered inside it is trapped there whatever its own `z-index` says, and the top
   * bar at `z-index: 3` drew straight over it, close button and all.
   */
  return createPortal(
    <>
      <div className="scrim" onClick={onClose} />
      <div className="sheet library" role="dialog" aria-label="Your videos">
        <div className="grab" />
        <div className="library-head">
          <b>From your videos</b>
          <button className="iconbtn" onClick={onClose} aria-label="Close" title="Close">
            <IconClose size={17} />
          </button>
        </div>

        <input
          className="library-find"
          value={find}
          autoFocus
          placeholder={`Search ${videos.length} videos`}
          onChange={(e) => setFind(e.target.value)}
        />

        <div className="library-list">
          {hits.map((v) => (
            <button key={v.assetId} className="library-item" onClick={() => onPick(v)}>
              <b>{v.title}</b>
              <small>{v.length}</small>
            </button>
          ))}
          {!hits.length ? <p className="muted">Nothing matches that.</p> : null}
        </div>
      </div>
    </>,
    document.body,
  )
}

/** One video already uploaded, as the picker needs it. */
type Reusable = { assetId: string; title: string; length: string }

/** Minutes and seconds, for a label that has to fit on a chip. */
function clock(ms: number): string {
  const total = Math.round(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

/** The card's heading, once the task is known: what it is asking for. */
const TITLES: Record<string, string> = {
  explainer: 'Your idea',
  dub: 'The video to dub',
  narrate: 'Your script',
  recap: 'The video to recap',
  clip_long_video: 'The long video',
  subtitle_only: 'Your video',
}

/** Under it, what happens to what is given. */
const LEDES: Record<string, string> = {
  explainer: 'Describe it. Lumina writes, pictures and voices it.',
  dub: 'Lumina listens, translates, then speaks it in the voice you pick.',
  narrate: 'Write or paste it, then add the photos or clips to show under it.',
  recap: 'Lumina listens, writes the story, and reads it over the picture.',
  clip_long_video: 'Lumina finds the moments worth posting. You choose which.',
  subtitle_only: 'Lumina listens, writes the captions, and you check them.',
}

/** What the box is for. */
const ASKS: Record<string, string> = {
  explainer: 'Describe it, paste a link, or drop an image to build it around.',
  dub: 'Drop the video you want dubbed.',
  narrate: 'Paste your script. It will be read out, word for word.',
  recap: 'Drop the video you want recapped. You read the recap before it is spoken.',
  clip_long_video: 'Drop the long video you want cut down.',
  subtitle_only: 'Drop the video you want subtitled.',
}

/** The button, while it is still waiting. */
const WAITING: Record<string, string> = {
  explainer: 'Describe it first',
  dub: 'Drop your video first',
  narrate: 'Write the script first',
  recap: 'Drop your video first',
  clip_long_video: 'Drop your video first',
  subtitle_only: 'Drop your video first',
}

/** The button, once there is a plan. */
const NEXT: Record<string, string> = {
  clip_long_video: 'See the moments',
  subtitle_only: 'Looks right · Next',
  dub: 'Looks right · Next',
  narrate: 'Looks right · Next',
  recap: 'Looks right · Next',
}

/**
 * Recent videos, to carry on from.
 *
 * Shown here rather than behind a menu because the moment to think "this is episode two" is
 * while writing the brief, not before choosing a task or after planning.
 *
 * It was a scrolling row of grey boxes, each labelled with its lane — which is the same word
 * on every one of them, so the only thing distinguishing three episodes of a series was a
 * truncated title. Now each one shows its opening frame and when it was made, which is what
 * a person actually recognises a past video by, and there is no scrollbar: four fit.
 */
function Series({ picked, onPick }: { picked: string | null; onPick: (title: string) => void }) {
  const projects = useProjects()
  const recent = (projects.data ?? []).filter((p) => p.current_plan_id).slice(0, 4)
  if (!recent.length) return null

  return (
    <div className="series">
      <div className="label">Following on from something?</div>
      <div className="series-row">
        {recent.map((p) => {
          const Art = RECIPE_ART[p.recipe] ?? RECIPE_ART.explainer!
          const on = picked === p.title
          return (
            <button
              key={p.id}
              className="series-card"
              data-on={on}
              aria-pressed={on}
              onClick={() => onPick(p.title)}
            >
              <span className="series-poster">
                {p.poster_asset_id ? (
                  <img src={assetUrl(p.poster_asset_id)} alt="" loading="lazy" />
                ) : (
                  // Nothing drawn yet — the lane's own diagram rather than an empty grey box.
                  <Art />
                )}
              </span>
              <span className="series-what">
                <b>{p.title}</b>
                <small>{ago(p.created_at)}</small>
              </span>
              {on ? (
                <span className="series-tick">
                  <IconCheck size={15} />
                </span>
              ) : null}
            </button>
          )
        })}
      </div>
    </div>
  )
}

/**
 * Turn a previous title into the opening of a brief.
 *
 * Written into the box rather than sent as hidden context, so the creator can see exactly what
 * the planner will be told and change it. A sequel where the link is invisible is one they
 * cannot correct when it goes wrong.
 */
function followUp(title: string, existing: string): string {
  const line = `A follow-up to "${title}". `
  const rest = existing.replace(SEQUEL, '')
  // Clicking the one already chosen unpicks it, so a mis-click is undoable without editing
  // the brief by hand.
  return sequelOf(existing) === title ? rest : line + rest
}

/** Which past video the brief currently says it follows on from, if any. */
const SEQUEL = /^A follow-up to "([^"]*)"\. /

function sequelOf(text: string): string | null {
  return SEQUEL.exec(text)?.[1] ?? null
}

/**
 * A look at what was attached.
 *
 * An object URL rather than a data URL: the file can be a gigabyte, and reading it into a
 * base64 string to show a 64-pixel square would freeze the tab. Revoked when it goes away,
 * because each one holds the whole file in memory until it is.
 */
function Thumb({ file }: { file: File }) {
  const [url, setUrl] = useState<string | null>(null)

  useEffect(() => {
    if (!file.type.startsWith('image/') && !file.type.startsWith('video/')) return
    const made = URL.createObjectURL(file)
    setUrl(made)
    return () => {
      URL.revokeObjectURL(made)
      setUrl(null)
    }
  }, [file])

  if (url && file.type.startsWith('video/')) {
    // Muted and preloading metadata only: this is a thumbnail, not a player, and the real
    // one is two screens away.
    return <video className="thumb" src={url} muted preload="metadata" />
  }
  if (url) return <img className="thumb" src={url} alt="" />
  return (
    <span className="thumb thumb-none">
      <IconPaperclip size={18} />
    </span>
  )
}

/** Size in the unit a person would say it in. */
function describe(file: File): string {
  const mb = file.size / 1024 / 1024
  const size = mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.max(1, Math.round(file.size / 1024))} KB`
  const kind = file.type.split('/')[0]
  return `${kind === 'image' ? 'Image' : kind === 'video' ? 'Video' : kind === 'audio' ? 'Audio' : 'File'} · ${size}`
}

/** `1.2 GB`, `340 MB` — a size as someone reads it off their phone. */
function bytes(n: number): string {
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)} GB`
  return `${Math.max(1, Math.round(n / 1024 ** 2))} MB`
}

/**
 * The file going up, in place of the button that sent it.
 *
 * Percent, size and time left, measured rather than guessed: the rate is the bytes sent since
 * the bar appeared over the time since, so a slow phone connection says "12 min left" instead
 * of a spinner that looks the same at 2% and at 98%.
 */
function UploadBar({ sent, total }: { sent: number; total: number }) {
  const began = useRef<{ at: number; sent: number } | null>(null)
  if (began.current === null) began.current = { at: Date.now(), sent }
  const pct = total ? Math.floor((sent / total) * 100) : 0
  const elapsed = (Date.now() - began.current.at) / 1000
  const rate = elapsed > 2 ? (sent - began.current.sent) / elapsed : 0
  const left = rate > 0 ? (total - sent) / rate : null
  const eta =
    pct >= 100
      ? 'Putting it together…'
      : left === null
        ? 'Starting…'
        : left < 60
          ? `${Math.max(1, Math.round(left))} s left`
          : `${Math.round(left / 60)} min left`
  return (
    <div
      className="upbar"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      aria-label="Uploading"
    >
      <i style={{ transform: `scaleX(${Math.min(1, sent / Math.max(1, total))})` }} />
      <span className="upbar-text">
        <b>Uploading {pct}%</b>
        <span>
          {bytes(sent)} of {bytes(total)} · {eta}
        </span>
      </span>
    </div>
  )
}

/** How long a picked video runs, read from the file on this device — null until known. */
function useFileLength(file: File | null): number | null {
  const [ms, setMs] = useState<number | null>(null)
  useEffect(() => {
    setMs(null)
    if (!file || !file.type.startsWith('video/')) return
    const url = URL.createObjectURL(file)
    const probe = document.createElement('video')
    probe.preload = 'metadata'
    probe.onloadedmetadata = () => {
      if (Number.isFinite(probe.duration)) setMs(Math.round(probe.duration * 1000))
    }
    probe.src = url
    return () => URL.revokeObjectURL(url)
  }, [file])
  return ms
}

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
import {
  type DragEvent,
  type MutableRefObject,
  type ReactNode,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'

import type { LanguageOut, PhaseOut, TariffOut } from '@lumina/client'

import { messageOf } from '../../api/errors'
import { useMediaLink } from '../../api/media'
import {
  preparingOf,
  useCreateProject,
  useLanguages,
  useProject,
  useProjects,
  useQuote,
  useRetryJob,
  useTariff,
  useUpload,
} from '../../api/queries'
import { RECIPES, speakMs } from '../data'
import { ago, formatLength } from '../time'
import type { Studio } from '../live'
import { useFindReplace } from '../FindReplace'
import { HeaderAction, View } from '../Shell'
import {
  IconCheck,
  IconClose,
  IconFilm,
  IconPaperclip,
  IconPause,
  IconPlay,
  IconUpload,
} from '../icons'
import { SubtitlesMenu } from '../SubtitlesMenu'
import { LaneList, startLane } from './Start'

/**
 * How many lines a script will be read as — the server's `split_sentences`: the creator's
 * own line breaks, then a cut after every sentence end. Counting line breaks alone called a
 * pasted paragraph of four sentences "1 line", beside "one picture per line".
 */
function scriptLines(text: string): number {
  return text
    .split('\n')
    .flatMap((block) => block.split(/(?<=[.!?…。！？။])/))
    .filter((line) => /[\p{L}\p{N}]/u.test(line)).length
}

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
  const [text, setText] = useState(() =>
    s.followOn ? followUp(s.followOn, '') : (s.seed?.text ?? ''),
  )
  const { followOn, setFollowOn, seed, setSeed } = s
  useEffect(() => {
    if (followOn) setFollowOn(null) // used once; a later brief starts empty
    if (seed) setSeed(null)
  }, [followOn, setFollowOn, seed, setSeed])
  //: A file dropped on the home's start bar arrives here: as the file, or on Narrate as the
  //: first of its pictures.
  const seededShot = Boolean(s.seed?.file && TAKES[spec.id]?.script)
  const [file, setFile] = useState<File | null>(() => (seededShot ? null : (s.seed?.file ?? null)))
  /*
   * The pictures a narrated video is cut from, in the order they were picked.
   *
   * A list because this lane is a sequence rather than a backdrop — real faceless video
   * changes visual every few seconds, so a three-minute script wants dozens. They cycle if
   * there are fewer than there are lines, which reads as a motif rather than a gap.
   */
  const [shots, setShots] = useState<File[]>(() =>
    seededShot && s.seed?.file ? [s.seed.file] : [],
  )
  const [words, setWords] = useState<File | null>(null)
  const [over, setOver] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const wordPicker = useRef<HTMLInputElement>(null)

  const upload = useUpload()
  const create = useCreateProject()
  /*
   * The project once it exists, while it is being prepared. Its steps run as jobs on the
   * server, so this page shows them as they finish — and shows them again after a reload, or
   * when the project is opened from the list before it is ready.
   */
  const made = useProject(s.projectId)
  const preparing = preparingOf(made.data)
  const retry = useRetryJob(s.projectId)
  const langs = useLanguages()
  const working = upload.isPending || create.isPending
  const takes = TAKES[spec.id] ?? PICTURE
  /*
   * Generate's own page, opened from the form's Continue.
   *
   * Generating asks for more than a file — the idea, its length, its language, a picture — so
   * the card beside the task list only says what happens next, and Continue opens a page with
   * room for all of it. Opened straight away when Home's "Next episode" brought a brief along.
   */
  const [generating, setGenerating] = useState(() => Boolean(s.followOn))
  //: What the idea box is being given: the label and the example change, the brief does not.
  const [from, setFrom] = useState<GenFrom>('idea')
  //: How long a generated video should run. 60 s is what the planner assumes when not told.
  const [targetMs, setTargetMs] = useState(60_000)
  //: Why Continue did nothing, said once it was pressed — the button itself always says
  //: Continue, as the design draws it, rather than its own missing-input message.
  const [nudge, setNudge] = useState<string | null>(null)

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
  const [narrator, setNarrator] = useState<Teller>('third')
  //: Recap only: how the video is looked at — stills, or watched whole by a model.
  const [look, setLook] = useState<'frames' | 'watch'>('frames')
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
        length: p.source_duration_ms ? formatLength(p.source_duration_ms) : 'video',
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
        sure +=
          Math.max(1, Math.ceil(length / 60_000)) *
          (t.recap_per_minute + (look === 'watch' ? t.recap_watch_per_minute : 0))
      } else {
        const translating = over(length) * t.translate_per_minute
        if (spoken === AUTO) maybe += translating
        else if (spoken !== into) sure += translating
      }
    }
    return { sure, maybe }
  }, [tariff.data, spec.id, takes.required, scripted, file, length, words, spoken, into, look])
  //: The estimate in words, a range when the language is still to be heard. Empty when there
  //: is nothing to charge or not enough known to say.
  const credits =
    price && (price.sure || price.maybe)
      ? price.maybe
        ? `${price.sure}–${price.sure + price.maybe} credits`
        : `${price.sure} credits`
      : ''
  /*
   * The line beside the button: what pressing it costs, or the rates it will follow.
   *
   * Once the file's length is known this is the estimate itself. Before that — no file yet, or
   * one already uploaded whose length this device cannot read — it is the price list in words,
   * from the server's tariff, so the line says something true rather than nothing.
   */
  const priceKnown = Boolean(price && file && length !== null)
  const priceLine = credits
    ? `About ${credits} for this step`
    : priceKnown
      ? 'Nothing to pay for this step'
      : rates(spec.id, tariff.data)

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
    setNudge(null)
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

  const attach = (picked: File | null | undefined) => {
    if (!picked) return
    setFile(picked)
    setFailed(null)
    setNudge(null)
  }

  const make = async () => {
    if (!ready) {
      setNudge(waiting)
      return
    }
    setFailed(null)
    setNudge(null)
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
      const project = await create.mutateAsync({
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
        //: Narrate's language is read off the script; every other lane says what comes out.
        language: scripted ? s.language : into,
        source_language: takes.required && !scripted ? spoken : null,
        ...(spec.id === 'recap' ? { narrator, look } : {}),
        ...(spec.id === 'explainer' ? { target_ms: targetMs } : {}),
        source_asset_id: source?.asset_id ?? reused?.assetId ?? null,
        source_asset_ids: pool.length ? pool : reused ? [reused.assetId] : [],
        transcript_asset_id: script?.asset_id ?? null,
      })
      //: Kept on the page, not navigated from: it is prepared in the background, and where
      //: to go next is decided once it is ready (below).
      s.setProjectId(project.id)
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

  if (phase !== 'idle' || preparing) {
    const failedStep = preparing?.steps.find((step) => step.state === 'failed')
    //: What it is being made in, from the project once the page is showing one it did not
    //: just send — after a reload, or opened from the list. The form has started over by then,
    //: at the channel's language, and a Burmese project said "Translating to English".
    const madeInto = (phase === 'idle' ? made.data?.language : undefined) ?? into
    return (
      <View>
        <ReadyGoes s={s} lane={spec.id} ready={made.data?.phases?.prepare?.status === 'ready'} />
        <Working
          preparation={made.data?.phases?.prepare ?? null}
          retrying={retry.isPending}
          onRetry={failedStep?.job_id ? () => retry.mutate(failedStep.job_id!) : null}
          onStartOver={() => {
            s.setProjectId(null)
            create.reset()
            setPhase('idle')
          }}
          spec={spec}
          phase={phase === 'sending' ? 'sending' : 'working'}
          translating={takes.required && !scripted && spec.id !== 'recap' && spoken !== madeInto}
          file={file}
          length={length}
          shots={shots}
          reused={reused}
          words={words}
          script={text}
          spoken={spoken === AUTO ? null : nameOf(langs.data, spoken)}
          into={nameOf(langs.data, madeInto)}
          narrator={narrator}
          sent={upload.progress}
          credits={credits}
          priceKnown={priceKnown}
          included={tariff.data?.included_minutes ?? null}
        />
      </View>
    )
  }

  //: The file picker, shared by the form and Generate's page: one input, its `accept` set
  //: from the task, so the browser never offers a file the server would refuse.
  const filePicker = (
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
  )

  const problem =
    failed || nudge ? (
      <p className="fineprint bf-problem" data-bad role="alert">
        {failed ?? nudge}
      </p>
    ) : null

  if (spec.id === 'explainer' && generating) {
    return (
      <View>
        <GenerateBrief
          from={from}
          setFrom={setFrom}
          text={text}
          setText={(t) => {
            setText(t)
            setNudge(null)
          }}
          file={file}
          onPicture={() => picker.current?.click()}
          onDropPicture={(f) => (accepts(f, takes.accept) ? attach(f) : undefined)}
          onClearPicture={() => {
            setFile(null)
            if (picker.current) picker.current.value = ''
          }}
          targetMs={targetMs}
          setTargetMs={setTargetMs}
          language={into}
          setLanguage={setInto}
          languages={langs.data ?? null}
          draft={tariff.data?.draft ?? null}
          finish={tariff.data?.scene_finish ?? null}
          onMake={() => void make()}
          working={working}
          problem={problem}
        />
        {filePicker}
      </View>
    )
  }

  //: The lanes that start from a video the creator already has.
  const fromVideo = takes.required && !scripted
  const lines = scriptLines(text)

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
          <LaneList chosen={spec.id} onPick={switchTo} onGenerate={() => s.go('generate')} />
        </section>

        <section
          className="card st-form bf-form"
          data-over={over}
          aria-label={spec.name}
          {...(spec.id === 'explainer' ? {} : drop)}
        >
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
          {fromVideo && !file && !reused ? (
            <div className="st-source">
              <button type="button" className="st-drop" onClick={() => picker.current?.click()}>
                <IconUpload size={26} />
                <b>Drop your video here</b>
                <small>
                  or <span>browse</span> · MP4 or MOV, up to 4 GB
                </small>
              </button>
              {mine.length ? (
                <button type="button" className="btn sm" onClick={() => setBrowsing(true)}>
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
                setNudge(null)
              }}
              onClose={() => setBrowsing(false)}
            />
          ) : null}

          {/*
           * The video, once there is one — and the place to name it.
           *
           * Naming is optional and only means something once there is a video to name, so the
           * box lives in the video's own row rather than as a field the form asks for up front.
           * Left empty, the video keeps the file's name.
           */}
          {fromVideo && (file || reused) ? (
            <div className="attached bf-attached">
              {file ? (
                <Thumb file={file} />
              ) : (
                <span className="thumb thumb-none">
                  <IconFilm size={18} />
                </span>
              )}
              <span className="attached-what bf-attached-what">
                <input
                  value={text}
                  placeholder={file ? file.name.replace(/\.[^.]+$/, '') : reused!.title}
                  aria-label="Name · optional"
                  title="Name it, or keep this one"
                  onChange={(e) => setText(e.target.value)}
                />
                <span>
                  {file
                    ? `${describe(file)}${length !== null ? ` · ${formatLength(length)}` : ''}`
                    : `Already uploaded · ${reused!.length}`}
                  {' · name it here if you like'}
                </span>
              </span>
              <button
                className="iconbtn"
                aria-label={file ? `Remove ${file.name}` : 'Choose a different video'}
                title={file ? 'Remove' : 'Choose a different video'}
                onClick={() => {
                  if (file) {
                    setFile(null)
                    if (picker.current) picker.current.value = ''
                  } else {
                    setReused(null)
                  }
                  setFailed(null)
                }}
              >
                <IconClose size={17} />
              </button>
            </div>
          ) : null}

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
          {fromVideo && langs.data ? (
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
                label={TARGET_LABEL[spec.id] ?? 'Captions in'}
                value={into}
                options={langs.data.filter((l) => l.can_render)}
                common={(l) => l.common_target ?? false}
                onChange={(code) => setInto(code)}
              />
            </div>
          ) : null}

          {/*
           * Narrate: the script, then the pictures it is read over.
           *
           * The pictures are shown rather than counted: the order is the edit — picture one
           * plays under line one — so it has to be visible. "3 files" says nothing about what
           * the video will look like.
           */}
          {scripted ? (
            <div className="bf-narrate">
              <label className="field st-field">
                <span>
                  Your script
                  {lines ? (
                    <small>
                      {lines} {lines === 1 ? 'line' : 'lines'} · about{' '}
                      {Math.max(1, Math.round(speakMs(text, s.language) / 1000))} s
                    </small>
                  ) : null}
                </span>
                <textarea
                  autoFocus
                  rows={6}
                  placeholder={ASKS[spec.id]}
                  value={text}
                  onChange={(e) => {
                    setText(e.target.value)
                    setNudge(null)
                  }}
                />
              </label>
              <div className="bf-shots">
                {shots.length ? (
                  <span className="bf-shot-row" role="list">
                    {shots.map((shot, i) => (
                      <span className="bf-shot" role="listitem" key={`${shot.name}-${i}`}>
                        <Thumb file={shot} />
                        <button
                          className="bf-shot-drop"
                          aria-label={`Remove ${shot.name}`}
                          title={`${i + 1}. ${shot.name} — remove`}
                          onClick={() => setShots((was) => was.filter((_, at) => at !== i))}
                        >
                          <IconClose size={11} />
                        </button>
                      </span>
                    ))}
                  </span>
                ) : null}
                {/* Matched to the lines they suit (`intelligence/footage.py`), not dealt in
                    order — and swappable under any line in the editor. */}
                <span className="bf-shots-say">
                  {shots.length
                    ? `${shots.length} ${shots.length === 1 ? 'picture' : 'photos and clips'} · each under the line it suits`
                    : 'Photos and clips · optional, a styled background without them'}
                </span>
                {mine.length ? (
                  <button type="button" className="btn sm quiet" onClick={() => setBrowsing(true)}>
                    From your videos
                  </button>
                ) : null}
                <button type="button" className="btn sm" onClick={() => picker.current?.click()}>
                  <IconPaperclip size={15} />
                  {shots.length ? 'Add more' : 'Add pictures'}
                </button>
              </div>
              {reused ? (
                <span className="bf-small">
                  Also using {reused.title} · {reused.length}{' '}
                  <button type="button" className="bf-link" onClick={() => setReused(null)}>
                    Remove
                  </button>
                </span>
              ) : null}
              <span className="bf-small">
                Read word for word. The language is worked out from the script.
              </span>
            </div>
          ) : null}

          {/* Generate: what happens next, and what it costs. Its brief has a page of its own. */}
          {spec.id === 'explainer' ? (
            <div className="raised bf-gen-note">
              <b>Next, describe it, paste a link, or add a picture.</b>
              <span>
                The script is free.
                {tariff.data
                  ? ` Each scene is drawn for ${tariff.data.draft} credits, and you only finish the scenes you pick.`
                  : ' You only finish the scenes you pick.'}
              </span>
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
           * How the video is looked at. Stills show where people are; watching shows what they
           * do between them and hears how things are said. Offered only where the server can
           * watch, so nobody picks something that is then refused.
           */}
          {spec.id === 'recap' && tariff.data?.can_watch ? (
            <div className="st-told">
              <span className="st-told-label" id="written-from">
                Written from
              </span>
              <div className="st-told-row" role="radiogroup" aria-labelledby="written-from">
                {LOOKS.map((x) => (
                  <button
                    key={x.id}
                    type="button"
                    role="radio"
                    aria-checked={look === x.id}
                    className="st-teller"
                    onClick={() => setLook(x.id)}
                  >
                    <b>{x.name}</b>
                    <small>
                      {x.id === 'watch'
                        ? `${x.hint} · +${tariff.data?.recap_watch_per_minute ?? 2} credits a minute`
                        : x.hint}
                    </small>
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
          {fromVideo ? (
            <div className="bf-srt" data-has={Boolean(words)} data-needed={deaf}>
              <label>
                <input
                  type="checkbox"
                  checked={Boolean(words)}
                  onChange={(e) => {
                    if (e.target.checked) {
                      wordPicker.current?.click()
                    } else {
                      setWords(null)
                      if (wordPicker.current) wordPicker.current.value = ''
                    }
                    setFailed(null)
                  }}
                />
                <span>I have the subtitle file (.srt) — use it instead of listening</span>
              </label>
              {words ? (
                <small>
                  {words.name} · {deaf ? 'these words will be used' : 'used instead of listening'}
                </small>
              ) : deaf ? (
                <small>Needed — this server cannot listen to speech yet. .srt, .vtt or .txt.</small>
              ) : null}
              <input
                ref={wordPicker}
                type="file"
                hidden
                accept=".srt,.vtt,.txt,text/plain"
                onChange={(e) => {
                  const picked = e.target.files?.[0] ?? null
                  //: `accept` is only a hint: "All files" lets a video through, and the server
                  //: would then read it as captions.
                  if (picked && !/\.(srt|vtt|txt)$/i.test(picked.name)) {
                    setWords(null)
                    e.target.value = ''
                    setFailed('That is not a subtitle file. Choose a .srt, .vtt or .txt file.')
                    return
                  }
                  setWords(picked)
                  setFailed(null)
                  setNudge(null)
                }}
              />
            </div>
          ) : null}

          {problem}

          <div className="st-form-foot">
            <span className="st-price">{priceLine}</span>
            <button
              className="btn primary"
              onClick={() => (spec.id === 'explainer' ? setGenerating(true) : void make())}
              disabled={working}
            >
              Continue
            </button>
          </div>

          {filePicker}
        </section>
      </div>
    </View>
  )
}

/** What Generate's idea box is being given. */
type GenFrom = 'idea' | 'link' | 'script'

const GEN_FROM: { id: GenFrom; name: string; label: string; example: string }[] = [
  {
    id: 'idea',
    name: 'An idea',
    label: 'Describe it',
    example:
      'Why the sky turns red at sunset, for curious kids. Warm, simple, and a little surprising.',
  },
  {
    id: 'link',
    name: 'A link',
    label: 'Paste a link to an article or a product page',
    example: 'https://',
  },
  {
    id: 'script',
    name: 'My script',
    label: 'Paste your script, one idea per line',
    example: 'At sunset, the blue is still there.\nIt just cannot reach you.',
  },
]

/** The lengths Generate offers, in the planner's own unit. */
const GEN_LENGTHS = [15_000, 30_000, 60_000]

/**
 * Generate's brief: the idea, how long, in which language, and a picture to build it around.
 *
 * Only what the planner takes. The design also draws a look, a cast, a shape and a voice here;
 * the server does not take those when a video is planned — the shape is chosen at export and
 * the voice on the storyboard — so they are not offered as if they did something.
 */
function GenerateBrief({
  from,
  setFrom,
  text,
  setText,
  file,
  onPicture,
  onDropPicture,
  onClearPicture,
  targetMs,
  setTargetMs,
  language,
  setLanguage,
  languages,
  draft,
  finish,
  onMake,
  working,
  problem,
}: {
  from: GenFrom
  setFrom: (f: GenFrom) => void
  text: string
  setText: (t: string) => void
  file: File | null
  onPicture: () => void
  onDropPicture: (f: File) => void
  onClearPicture: () => void
  targetMs: number
  setTargetMs: (ms: number) => void
  language: string
  setLanguage: (code: string) => void
  languages: LanguageOut[] | null
  draft: number | null
  finish: number | null
  onMake: () => void
  working: boolean
  problem: ReactNode
}) {
  const at = GEN_FROM.find((f) => f.id === from) ?? GEN_FROM[0]!
  const [over, setOver] = useState(false)
  //: With a picture every scene shows it, so the first draft has nothing to draw and is free.
  const toDraft = file ? 0 : draft

  return (
    <div
      className="bf-gen"
      data-over={over}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        const dropped = e.dataTransfer.files?.[0]
        if (dropped) onDropPicture(dropped)
      }}
    >
      <section className="bf-gen-main" aria-label="Brief">
        <div className="bf-gen-top">
          <div className="bf-gen-title">
            <h1>What's the video?</h1>
            <span className="bf-chip">Beta</span>
          </div>
          <div className="bf-seg" role="tablist" aria-label="Start from">
            {GEN_FROM.map((f) => (
              <button
                key={f.id}
                type="button"
                role="tab"
                aria-selected={f.id === from}
                className={f.id === from ? 'on' : undefined}
                onClick={() => setFrom(f.id)}
              >
                {f.name}
              </button>
            ))}
          </div>
        </div>

        <label className="field bf-gen-ask">
          <span>{at.label}</span>
          <textarea
            autoFocus
            value={text}
            placeholder={at.example}
            onChange={(e) => setText(e.target.value)}
          />
        </label>

        {/*
         * One picture, shown in every scene. The planner takes exactly one and builds the
         * whole video on it, so this is a single tile and its Add, not a library of references.
         */}
        <div className="bf-gen-block">
          <span className="bf-label">A picture to build it around · shown in every scene</span>
          <div className="bf-refs">
            {file ? (
              <div className="bf-ref">
                <span className="bf-ref-pic">
                  <Thumb file={file} />
                  <button
                    type="button"
                    className="bf-shot-drop"
                    aria-label={`Remove ${file.name}`}
                    title="Remove"
                    onClick={onClearPicture}
                  >
                    <IconClose size={11} />
                  </button>
                </span>
                <b>{file.name}</b>
                <small>{describe(file).split(' · ')[1]}</small>
              </div>
            ) : (
              <button type="button" className="bf-ref bf-ref-add" onClick={onPicture}>
                <span className="bf-ref-pic">
                  <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true">
                    <path
                      d="M10 4v12M4 10h12"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                    />
                  </svg>
                </span>
                <b>Add</b>
                <small>Photo or logo</small>
              </button>
            )}
            <p className="bf-small bf-ref-say">
              Optional. Without one, every scene is drawn for this video.
            </p>
          </div>
        </div>

        <div className="bf-gen-row">
          <div className="field">
            <span>Length</span>
            <div className="bf-seg" role="radiogroup" aria-label="Length">
              {GEN_LENGTHS.map((ms) => (
                <button
                  key={ms}
                  type="button"
                  role="radio"
                  aria-checked={ms === targetMs}
                  className={ms === targetMs ? 'on' : undefined}
                  onClick={() => setTargetMs(ms)}
                >
                  {ms / 1000} s
                </button>
              ))}
            </div>
          </div>
          {languages ? (
            <Pick
              label="Language"
              value={language}
              options={languages.filter((l) => l.can_render)}
              common={(l) => l.common_target ?? false}
              onChange={setLanguage}
            />
          ) : null}
        </div>
        {problem}
      </section>

      <aside className="bf-gen-side" aria-label="What happens next">
        <div className="card bf-next">
          <b className="bf-next-title">What happens next</b>
          <ol>
            <li>
              <i>1</i>
              <span>
                <b>Lumina writes the script</b>
                <small>Free · you can change every line</small>
              </span>
            </li>
            <li>
              <i>2</i>
              <span>
                <b>A quick draft of every scene</b>
                <small>
                  {file
                    ? 'Free with a picture · it is shown in every scene'
                    : draft !== null
                      ? `${draft} credits for the whole storyboard`
                      : 'Priced for the whole storyboard'}
                </small>
              </span>
            </li>
            <li>
              <i>3</i>
              <span>
                <b>Finish only the scenes you choose</b>
                <small>
                  {finish !== null ? `From ${finish} credits a scene` : 'Priced a scene'}
                </small>
              </span>
            </li>
          </ol>
          <i className="bf-rule" aria-hidden="true" />
          <div className="bf-next-total">
            <span>To your first draft</span>
            <b>{toDraft ?? '—'}</b>
          </div>
          <button className="btn primary block lg" onClick={onMake} disabled={working}>
            Write the script
          </button>
        </div>
        <p className="bf-side-note">
          Nothing is spent until you approve the script. Anything that fails is refunded.
        </p>
        {/*
         * Carry on from something already made.
         *
         * `design-brief.md` calls series memory the thing that should "feel automatic, not
         * configured" — episode two inheriting the voice, palette and caption style of episode
         * one. The identity kit already does that half, because it lives on the channel. What
         * was missing was any way to say *this one follows that one*.
         */}
        <Series picked={sequelOf(text)} onPick={(title) => setText(followUp(title, text))} />
      </aside>
    </div>
  )
}

/**
 * While a project is made and prepared: the file on the left, the steps up to the check on
 * the right.
 *
 * The upload is watched as bytes; after it, the steps are the server's own (`preparation`),
 * each shown done only once the job that ran it said so, the running one timed by a clock that
 * counts rather than predicts. Before the project exists they are the lane's usual steps, all
 * waiting. The list ends at the check; what happens after it is not listed, so four rows do
 * not read as four things still to sit through.
 *
 * Once the upload is done the tab can be closed: preparing runs on the server, and the
 * project reopens here — from a reload or from the list — until it is ready. A step that
 * failed says why, and can be tried again without redoing the steps before it.
 */
function Working({
  preparation,
  retrying,
  onRetry,
  onStartOver,
  spec,
  phase,
  translating,
  file,
  length,
  shots,
  reused,
  words,
  script,
  spoken,
  into,
  narrator,
  sent,
  credits,
  priceKnown,
  included,
}: {
  /** The server's steps, once the project exists. */
  preparation: PhaseOut | null
  retrying: boolean
  /** Tries the failed step again; null when nothing failed. */
  onRetry: (() => void) | null
  onStartOver: () => void
  spec: (typeof RECIPES)[number]
  phase: 'sending' | 'working'
  /** Whether the words are translated, which is when translating gets a row of its own. */
  translating: boolean
  file: File | null
  length: number | null
  shots: File[]
  reused: Reusable | null
  words: File | null
  script: string
  /** The spoken language's name, or null while it is still to be worked out. */
  spoken: string | null
  into: string
  narrator: Teller
  sent: { sent: number; total: number } | null | undefined
  credits: string
  priceKnown: boolean
  included: number | null
}) {
  const says = WORKING[spec.id] ?? WORKING.explainer!
  const shown = file ?? shots[0] ?? null
  const uploading = phase === 'sending' && sent
  const failed = preparation?.status === 'failed'
  const steps = workSteps(spec.id, {
    preparation,
    phase,
    file,
    shots,
    reused,
    words,
    script,
    spoken,
    into,
    translating,
    narrator,
  })
  const size = file
    ? bytes(file.size)
    : shots.length
      ? bytes(shots.reduce((n, f) => n + f.size, 0))
      : null

  return (
    <div className="bf-work" data-still={Boolean(shown || reused)}>
      {shown || reused ? (
        <div className="bf-work-still">
          {shown ? <Thumb file={shown} /> : <span className="thumb thumb-none" />}
          <span className="bf-work-file">
            <b>
              {file
                ? file.name
                : shots.length
                  ? `${shots.length} ${shots.length === 1 ? 'picture' : 'photos and clips'}`
                  : reused!.title}
            </b>
            {uploading ? (
              <UploadBar sent={sent.sent} total={sent.total} />
            ) : (
              <>
                <i className="bf-work-bar" data-done={phase === 'working' || !shown} />
                <small>
                  {phase === 'working' || !shown
                    ? reused && !shown
                      ? `Already uploaded · ${reused.length}`
                      : `Uploaded · ${[size, length !== null ? formatLength(length) : null].filter(Boolean).join(' · ')}`
                    : 'Getting ready to upload…'}
                </small>
              </>
            )}
          </span>
        </div>
      ) : null}

      <div className="bf-work-main">
        <div className="bf-work-head">
          <h1>{says.head}</h1>
          <p>{says.lede}</p>
        </div>

        <ol className="card bf-steps" aria-label="Progress">
          {steps.map((step) => (
            <li key={step.name} className="bf-step" data-state={step.at}>
              <span className="bf-step-mark" aria-hidden="true">
                {step.at === 'done' ? <IconCheck size={12} /> : null}
              </span>
              <span className="bf-step-what">
                <b>{step.name}</b>
                {step.note ? <small>{step.note}</small> : null}
              </span>
              <span className="bf-step-when">
                {step.at === 'done' ? (
                  'done'
                ) : step.at === 'now' ? (
                  <Since key={step.name} />
                ) : step.at === 'failed' ? (
                  'stopped'
                ) : (
                  ''
                )}
              </span>
              <span className="sr-only">
                {step.at === 'done'
                  ? 'Done'
                  : step.at === 'now'
                    ? 'Running now'
                    : step.at === 'failed'
                      ? 'Stopped'
                      : 'Waiting'}
              </span>
            </li>
          ))}
        </ol>

        {failed ? (
          <p className="bf-work-failed" role="alert">
            {preparation?.error ?? 'This stopped before it was ready.'} Nothing was charged.
          </p>
        ) : null}

        <div className="bf-work-note">
          <span className="bf-held">
            <i />
            {credits
              ? `About ${credits} · taken only once it has worked`
              : spec.id === 'explainer'
                ? 'Free · writing the script costs nothing'
                : priceKnown && included
                  ? `Free so far · the first ${included} minutes are included`
                  : 'Charged only once it has worked'}
          </span>
          <span className="bf-small">
            {phase === 'sending' && !preparation
              ? 'Keep this tab open while it uploads.'
              : 'You can close this tab. It carries on, and opens from Your videos.'}
          </span>
        </div>

        {/*
         * The next step, named — and not pressable until it exists. The page opens it by itself
         * the moment the words are back, so this says where that is rather than waiting for a
         * press. There is no Stop: the server finishes a step it has started, and charges only
         * if it worked. A step that failed offers to try it again, or to start over.
         */}
        {failed ? (
          <div className="bf-work-actions">
            <button className="btn ghost" onClick={onStartOver}>
              Start over
            </button>
            {onRetry ? (
              <button className="btn primary" onClick={onRetry} disabled={retrying}>
                {retrying ? 'Trying again…' : 'Try again'}
              </button>
            ) : null}
          </div>
        ) : null}
        <div className="bf-work-actions" hidden={failed}>
          <button className="btn primary" disabled title="Opens by itself when it is ready">
            {READY_TO[spec.id] ?? 'Check the words'}
          </button>
        </div>
      </div>
    </div>
  )
}

/**
 * Where a new project goes once it is ready, for the lanes whose next step is another page.
 *
 * A clip has nothing to confirm here: what was found is the moments, and they are chosen on
 * their own screen. Showing one moment's lines first, before the creator has seen that there
 * were others, read as "this is your clip" — a decision not yet made. Generate's next step is
 * the script itself, the page its button promised ("Write the script"). Every other lane
 * stays: its words are checked on this page, which shows them once the plan arrives.
 */
function ReadyGoes({ s, lane, ready }: { s: Studio; lane: string; ready: boolean }) {
  const gone = useRef(false)
  useEffect(() => {
    if (!ready || gone.current || s.screen !== 'recipe') return
    if (lane === 'clip_long_video' || lane === 'explainer') {
      gone.current = true
      s.go(lane === 'explainer' ? 'script' : 'clips')
    }
  }, [ready, lane, s])
  return null
}

/** One step on the working screen. */
type WorkStep = { name: string; note: string; at: StepAt }
type StepAt = 'done' | 'now' | 'todo' | 'failed'

/*
 * Each lane's prepare steps, as `domain/recipes.py` lists them — shown, all waiting, only in
 * the moment before the project exists. The server's own list replaces this as soon as it does.
 */
const PREPARES: Record<string, string[]> = {
  explainer: ['plan', 'translate'],
  dub: ['audio', 'transcribe', 'plan', 'translate'],
  narrate: ['write', 'plan', 'pictures', 'translate'],
  recap: ['audio', 'transcribe', 'write', 'plan'],
  clip_long_video: ['audio', 'transcribe', 'analyze', 'plan', 'translate'],
  subtitle_only: ['audio', 'transcribe', 'plan', 'translate'],
}

//: When two steps share a row, the row is as far along as the less finished of them.
const BEHIND: Record<StepAt, number> = { done: 0, todo: 1, now: 2, failed: 3 }

/**
 * The steps up to the check, as the creator thinks of them, for one task.
 *
 * The server's steps, in words a person would name — "Listening", not `transcribe`. A step
 * nobody would name on its own (laying out the lines of a dub, translating a video that is not
 * a translation) shares the row before it, which is done only once both are. Only the upload
 * is watched from here; every later row is as the server reports it.
 */
function workSteps(
  lane: string,
  w: {
    preparation: PhaseOut | null
    phase: 'sending' | 'working'
    file: File | null
    shots: File[]
    reused: Reusable | null
    words: File | null
    script: string
    spoken: string | null
    into: string
    translating: boolean
    narrator: Teller
  },
): WorkStep[] {
  const listen: [string, string] = w.words
    ? ['Reading your subtitle file', w.words.name]
    : ['Listening', w.spoken ?? 'Working out the language']
  const lines = scriptLines(w.script)
  const named = (stage: string): [string, string] | null => {
    switch (stage) {
      //: Listening is two steps — the sound made ready, then heard — and one row: hearing
      //: shares the row it follows, which is done once both are.
      case 'audio':
        return lane === 'recap' && !w.words
          ? ['Watching and listening', w.spoken ?? 'Working out the language']
          : listen
      case 'analyze':
        return ['Finding the moments', 'The parts worth posting']
      case 'write':
        return lane === 'recap'
          ? [
              'Writing the story',
              TELLERS.find((t) => t.id === w.narrator)?.writing ?? 'As a storyteller tells it',
            ]
          : ['Reading your script', `${lines} ${lines === 1 ? 'line' : 'lines'}`]
      case 'plan':
        return lane === 'explainer'
          ? ['Writing the script', 'Free · you can change every line']
          : lane === 'subtitle_only'
            ? ['Timing the lines', 'Split so they are easy to read']
            : null
      case 'pictures':
        return w.shots.length || w.reused
          ? ['Matching pictures', 'Each under the line it suits']
          : ['Setting your lines', 'Over a styled background']
      case 'translate':
        return w.translating
          ? [`Translating to ${w.into}`, 'Line by line, for you to read first']
          : null
      default:
        return null
    }
  }
  const server: { stage: string; at: StepAt }[] =
    w.preparation?.steps.map((step) => ({ stage: step.stage, at: step.state })) ??
    (PREPARES[lane] ?? []).map((stage) => ({ stage, at: 'todo' as StepAt }))
  const middle: WorkStep[] = []
  for (const step of server) {
    const label = named(step.stage)
    const last = middle[middle.length - 1]
    if (label) middle.push({ name: label[0], note: label[1], at: step.at })
    else if (last && BEHIND[step.at] > BEHIND[last.at]) last.at = step.at
  }
  const sentSomething = Boolean(w.file || w.shots.length)
  const out: WorkStep[] = []
  if (sentSomething || w.reused) {
    out.push({
      name: sentSomething ? (w.phase === 'sending' ? 'Uploading' : 'Uploaded') : 'Already uploaded',
      note: w.file
        ? bytes(w.file.size)
        : w.shots.length
          ? `${w.shots.length} ${w.shots.length === 1 ? 'file' : 'files'}`
          : (w.reused?.title ?? ''),
      at: sentSomething && w.phase === 'sending' ? 'now' : 'done',
    })
  }
  const started = out.length === 0 || out[0]!.at === 'done'
  //: Before the project exists, its first step is about to start once the upload is done.
  if (!w.preparation && started && middle[0]) middle[0].at = 'now'
  out.push(...middle)
  out.push({
    name: lane === 'clip_long_video' ? 'Ready to pick' : 'Ready to check',
    note: '',
    at: 'todo',
  })
  return out
}

/**
 * Time on the running step, counted rather than predicted.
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
  return <>{formatLength(now - began)}</>
}

/** The disabled button on the working screen: where the page goes next, by task. */
const READY_TO: Record<string, string> = {
  subtitle_only: 'Check the words',
  dub: 'Check the words',
  narrate: 'Check the words',
  recap: 'Check the recap',
  clip_long_video: 'See the moments',
  explainer: 'See the script',
}

/** The target language's label on the form, by task. */
const TARGET_LABEL: Record<string, string> = {
  subtitle_only: 'Captions in',
  dub: 'Dub into',
  recap: 'Recap spoken in',
  clip_long_video: 'Captions in',
}

/**
 * The price list in words, for the line beside Continue before a file says how long it is.
 *
 * From the server's tariff, so it moves when the prices do. Empty until the tariff arrives
 * rather than a number that might be wrong.
 */
function rates(lane: string, t: TariffOut | undefined): string {
  if (!t) return ''
  const first = `First ${t.included_minutes} minutes included`
  const per = (n: number) => `${n} ${n === 1 ? 'credit' : 'credits'} a minute`
  switch (lane) {
    case 'recap':
      return `About ${per(t.recap_per_minute)} to write · voice priced when you pick it`
    case 'dub':
      return `${first} · then ${per(t.listen_per_minute + t.translate_per_minute)} · voice priced when you pick it`
    case 'clip_long_video':
      return `${t.find_moments} credits to find the moments · ${first.toLowerCase()}, then ${t.listen_per_minute} a minute`
    case 'narrate':
      return `${t.write_script} credits to match pictures · voice priced when you pick it`
    case 'explainer':
      return `The script is free · each scene is drawn for ${t.draft} credits`
    default:
      return `${first} · then ${per(t.listen_per_minute)}`
  }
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
    head: 'Watching the video',
    lede: 'Lumina follows the story scene by scene, then writes a recap you can read and fix.',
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
    head: 'Writing the script',
    lede: 'The script and its scenes come first. Nothing is drawn until you approve them.',
  },
}

/** How a recap looks at the video: stills, or watching the whole of it, sound and all. */
const LOOKS: { id: 'frames' | 'watch'; name: string; hint: string }[] = [
  { id: 'frames', name: 'Dialogue and stills', hint: 'What is said, and stills from each scene' },
  //: Said where it is chosen: this is the one step that sends the video itself to Google.
  {
    id: 'watch',
    name: 'Watching the video',
    hint: 'Every second, with its sound, by Google Gemini',
  },
]

/** Who tells a recap (`intelligence.recap.Narrator`). */
type Teller = 'third' | 'first' | 'retell' | 'voiced'

/**
 * Recap's narrators, each with a few words on how it tells the story, and what the progress
 * row says while one is written. Short on purpose: four cards share one row, and an example
 * sentence under each made the row two rows deep.
 */
const TELLERS: { id: Teller; name: string; hint: string; writing: string }[] = [
  {
    id: 'third',
    name: 'A storyteller',
    hint: 'Third person',
    writing: 'As a storyteller tells it',
  },
  {
    id: 'first',
    name: 'The main character',
    hint: 'First person',
    writing: 'As the main character tells it',
  },
  {
    id: 'retell',
    name: 'A fast retell',
    hint: 'Acts the dialogue out, fast',
    writing: 'Acting it out, fast',
  },
  {
    id: 'voiced',
    name: 'One voice for everyone',
    hint: 'Each character’s own lines',
    writing: 'Voicing every character',
  },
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
        {auto ? <option value={AUTO}>Detect it for me</option> : null}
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

/**
 * Once there is a plan: every line, to read and fix before anything is made from it.
 *
 * The video on the left, playing the line being checked with its words over the picture; the
 * lines on the right, as heard and as they will be used. The one way on — "Looks right" — is
 * in the header, where every step of a video keeps it.
 */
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
  //: The line being checked: the one last pressed, or the one the video is playing.
  const [active, setActive] = useState<string | null>(null)
  const player = useRef<PlayerHandle | null>(null)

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
   * moments that carry a caption.
   */
  const seconds = Math.round(
    (s.durationMs || s.scenes.reduce((n, x) => n + x.durationMs, 0)) / 1000,
  )

  const credits = quote.data?.credits ?? 0
  const lines = s.scenes.length
  //: Where each line starts in the video, when it is cut from one; the order otherwise.
  const timed = s.scenes.some((x) => x.sourceStartMs !== null)
  //: The video beside the lines, when they were heard in one.
  const watchable = timed && Boolean(s.sourceAssetId)
  const spokenName = s.sourceLanguage ? nameOf(langs.data, s.sourceLanguage) : 'Original'
  const targetName = nameOf(langs.data, s.planLanguage)
  //: Matches are marked only while the search is open: a highlight from a search the creator
  //: has put away is a mark with no explanation.
  const marked = (id: string) =>
    finding ? (finder.current === id ? 'current' : finder.matches.has(id) || undefined) : undefined
  //: What the video comes back as, said once at the foot rather than as a fact to decode.
  const shape =
    s.keepsWholeSource || (s.recipe === 'clip_long_video' && cutTo !== null)
      ? cutTo !== null
        ? //: Once it has been edited, "comes back whole" is no longer true.
          `Cut to ${cutTo.clips} ${cutTo.clips === 1 ? 'clip' : 'clips'}, ${formatLength(cutTo.ms)}.`
        : `Your video comes back whole, ${formatLength(seconds * 1000)}.`
      : `${seconds} seconds in all.`

  const pressLine = (id: string, play: boolean) => {
    setActive(id)
    const scene = s.scenes.find((x) => x.id === id)
    if (scene?.sourceStartMs != null) {
      player.current?.seek(
        scene.sourceStartMs,
        play ? scene.sourceStartMs + scene.durationMs : null,
      )
    }
  }

  return (
    <View full>
      <HeaderAction>
        <button className="btn primary sm" onClick={onNext}>
          {NEXT[spec.id] ?? 'Show me a draft'}
        </button>
      </HeaderAction>

      <div className="bf-words" data-video={watchable}>
        {watchable ? (
          <WordsPlayer
            s={s}
            handle={player}
            onLine={(id) => setActive(id)}
            pressed={s.scenes.find((x) => x.id === active) ?? null}
            lineAt={(ms) =>
              s.scenes.find(
                (x) =>
                  x.sourceStartMs !== null &&
                  ms >= x.sourceStartMs &&
                  ms < x.sourceStartMs + x.durationMs,
              ) ?? null
            }
          />
        ) : null}

        <section className="bf-words-main" aria-label={CHECK[spec.id] ?? 'Check the script'}>
          <div className="bf-words-head">
            <div className="bf-words-title">
              <h1>{CHECK[spec.id] ?? 'Check the script'}</h1>
              <span>
                {lines} {lines === 1 ? 'line' : 'lines'} · {FIX[spec.id] ?? FIX.explainer}
              </span>
              {/* The outcome in one plain sentence, where the plan wrote one of its own. */}
              {s.summary && !s.sourceAssetId ? <small>{s.summary}</small> : null}
            </div>
            <div className="bf-words-tools">
              <button
                type="button"
                className="btn sm"
                aria-expanded={finding}
                aria-label="Find and replace"
                onClick={() => setFinding((was) => !was)}
              >
                <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
                  <circle cx="6" cy="6" r="4" stroke="currentColor" strokeWidth="1.4" />
                  <path
                    d="M9 9l3 3"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    strokeLinecap="round"
                  />
                </svg>
                <span>Find and replace</span>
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

          {finding ? <div className="cues-find st-find bf-find">{finder.ui}</div> : null}

          {/*
           * Two columns, because this screen's job is comparison.
           *
           * Stacked, the eye travels down and back for every pair and the two languages read as
           * one paragraph in two scripts. Side by side they read as what they are: the same
           * line, twice. The left is what was heard and is not editable; the right is what will
           * be burnt in, and is.
           */}
          <div className="bf-legend" data-compare={compare} aria-hidden="true">
            <span>{timed ? 'Time' : '#'}</span>
            {compare ? <span>Heard · {spokenName}</span> : null}
            <span>{compare ? `${targetName} · ${OUT[spec.id] ?? 'the line'}` : 'Line'}</span>
            <span>Length</span>
          </div>
          <ol className="cues bf-lines" data-compare={compare}>
            {s.scenes.map((scene, i) => {
              //: The caption itself, in the language it is for. Falls back to the scene's own
              //: line so a project that is not a translation reads normally.
              const target = scene.translations?.[s.planLanguage] ?? scene.line
              const flipped = inEnglish.has(scene.id)
              //: What it is checked against: as spoken, or in English if this line was flipped.
              const beside = flipped ? (scene.translations?.en ?? '') : scene.line
              //: Only a line that is not already English has anything to switch to.
              const canFlip = Boolean(scene.spokenLanguage && scene.spokenLanguage !== 'en')
              const stamp =
                timed && scene.sourceStartMs !== null
                  ? at(scene.sourceStartMs)
                  : String(i + 1).padStart(2, '0')
              return (
                <li
                  className="cue bf-line"
                  key={scene.id}
                  data-scene={scene.id}
                  data-match={marked(scene.id)}
                  data-on={active === scene.id || undefined}
                  onClick={(e) => {
                    //: Pressing a line plays it; pressing into its words is for fixing them.
                    const into = (e.target as HTMLElement).closest('textarea, button')
                    if (!into) pressLine(scene.id, true)
                  }}
                >
                  {watchable && scene.sourceStartMs !== null ? (
                    <button
                      type="button"
                      className="cue-n bf-stamp"
                      onClick={() => pressLine(scene.id, true)}
                      aria-label={`Play the line at ${stamp}`}
                      title="Play this line"
                    >
                      {stamp}
                    </button>
                  ) : (
                    <span className="cue-n bf-stamp">{stamp}</span>
                  )}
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
                    onFocus={() => pressLine(scene.id, false)}
                    onCommit={(text) => s.setCaptionText(scene.id, text)}
                  />
                  <span className="cue-len">{scene.time}</span>
                </li>
              )
            })}
          </ol>

          <div className="bf-words-foot">
            <span>Nothing has been made yet. {shape}</span>
            <span>
              {credits ? (
                <>
                  To make it: <b>{credits} credits</b>
                </>
              ) : (
                <>
                  To make it: <b data-free>nothing yet</b>
                </>
              )}
            </span>
          </div>
        </section>
      </div>
    </View>
  )
}

/** What the player beside the lines can be asked to do. */
type PlayerHandle = { seek: (ms: number, stopAt: number | null) => void }

/**
 * The video beside the lines, with the line being checked over the picture.
 *
 * The light copy where one exists, as in the editor: play starts at once and a seek lands where
 * it is asked. Pressing a line plays that line and stops at its end, so checking one line is
 * hearing one line — not the rest of the video after it.
 */
function WordsPlayer({
  s,
  handle,
  onLine,
  lineAt,
  pressed,
}: {
  s: Studio
  /** The line last pressed, shown while the playhead is between lines. */
  pressed: Studio['scenes'][number] | null
  handle: MutableRefObject<PlayerHandle | null>
  onLine: (id: string) => void
  lineAt: (ms: number) => Studio['scenes'][number] | null
}) {
  const id = s.sourceAssetId
  const light = (id && s.sequence?.videos.find((v) => v.asset_id === id)?.proxy_asset_id) || id
  const media = useMediaLink(light)
  const video = useRef<HTMLVideoElement>(null)
  const stopAt = useRef<number | null>(null)
  const [now, setNow] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [shape, setShape] = useState<number | null>(null)

  handle.current = {
    seek: (ms, until) => {
      const v = video.current
      if (!v) return
      v.currentTime = ms / 1000
      setNow(ms)
      stopAt.current = until
      if (until !== null) void v.play().catch(() => undefined)
    },
  }

  //: The line at the playhead; before the first line starts, the one pressed, or the first.
  const line = lineAt(now) ?? (now < 1 ? (pressed ?? s.scenes[0] ?? null) : pressed)
  const words = line ? (line.translations?.[s.planLanguage] ?? line.line) : ''
  const total = s.durationMs || (video.current?.duration ?? 0) * 1000

  return (
    <aside className="bf-player" aria-label="Video">
      <div
        className="bf-frame"
        style={shape ? { aspectRatio: String(shape) } : undefined}
        data-wide={shape !== null && shape > 1}
      >
        {media ? (
          <video
            ref={video}
            src={media.url}
            crossOrigin={media.cors}
            playsInline
            preload="metadata"
            onLoadedMetadata={(e) => {
              const v = e.currentTarget
              if (v.videoWidth && v.videoHeight) setShape(v.videoWidth / v.videoHeight)
            }}
            onTimeUpdate={(e) => {
              const ms = e.currentTarget.currentTime * 1000
              setNow(ms)
              if (stopAt.current !== null && ms >= stopAt.current) {
                e.currentTarget.pause()
                stopAt.current = null
              }
              const at = lineAt(ms)
              if (at && !e.currentTarget.paused) onLine(at.id)
            }}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
          />
        ) : null}
        {words ? (
          <span className="bf-frame-words" lang={s.planLanguage}>
            {words}
          </span>
        ) : null}
      </div>
      <div className="bf-player-bar">
        <button
          type="button"
          className="btn sm bf-play"
          aria-label={playing ? 'Pause' : 'Play'}
          disabled={!media}
          onClick={() => {
            const v = video.current
            if (!v) return
            stopAt.current = null
            if (v.paused) void v.play().catch(() => undefined)
            else v.pause()
          }}
        >
          {playing ? <IconPause size={14} /> : <IconPlay size={14} />}
        </button>
        <span className="bf-time">
          <b>{formatLength(now)}</b> / {formatLength(total)}
        </span>
      </div>
      <p className="bf-small bf-player-say">Press a line to hear it.</p>
    </aside>
  )
}

/** What to fix on this page, by task, after the line count. */
const FIX: Record<string, string> = {
  dub: 'fix a name or a word before the voice speaks it',
  recap: 'fix a name or a word before the voice speaks it',
  narrate: 'fix a word before the voice reads it',
  subtitle_only: 'fix a name or a word before it goes on screen',
  clip_long_video: 'fix a name or a word before it goes on screen',
  explainer: 'fix a line before anything is drawn',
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
  onFocus,
}: {
  value: string
  onCommit: (text: string) => void
  className?: string
  lang?: string
  onFocus?: () => void
}) {
  const [draft, setDraft] = useState(value)
  const box = useRef<HTMLTextAreaElement>(null)

  //: Follow the server when it changes underneath — a translation landing, or the same line
  //: edited on the other screen — but never while the creator is part way through typing.
  useEffect(() => {
    if (document.activeElement !== box.current) setDraft(value)
  }, [value])

  //: Height follows content, so a wrapped caption is fully visible while it is being fixed —
  //: measured again once the fonts arrive and when the window changes width, since either
  //: moves where the line wraps.
  useEffect(() => {
    const el = box.current
    if (!el) return
    const fit = () => {
      el.style.height = 'auto'
      el.style.height = `${el.scrollHeight}px`
    }
    fit()
    void document.fonts?.ready.then(fit)
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [draft])

  return (
    <textarea
      ref={box}
      className={className}
      lang={lang}
      rows={1}
      value={draft}
      spellCheck={false}
      onFocus={onFocus}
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

/** The card's heading, once the task is known: what it is asking for. */
const TITLES: Record<string, string> = {
  explainer: 'Your idea',
  dub: 'The video to dub',
  narrate: 'Your footage',
  recap: 'The video to recap',
  clip_long_video: 'The long video',
  subtitle_only: 'Your video',
}

/** Under it, what happens to what is given. */
const LEDES: Record<string, string> = {
  explainer: 'Describe it. Lumina writes, pictures and voices it.',
  dub: 'Lumina listens, translates, then speaks it in the voice you pick.',
  narrate: 'Add the clips or photos, then write or paste the script.',
  recap: 'Lumina watches it, writes the story, and reads it over the picture.',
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
 * Shown beside the brief rather than behind a menu because the moment to think "this is
 * episode two" is while writing it, not before choosing a task or after planning. Each is a
 * plain row with its name and when it was made — what a person recognises a past video by —
 * in the place the design keeps for ideas to start from.
 */
function Series({ picked, onPick }: { picked: string | null; onPick: (title: string) => void }) {
  const projects = useProjects()
  const recent = (projects.data ?? []).filter((p) => p.current_plan_id).slice(0, 4)
  if (!recent.length) return null

  return (
    <div className="bf-series">
      <span className="bf-side-note">Or follow on from one of these</span>
      {recent.map((p) => {
        const on = picked === p.title
        return (
          <button
            key={p.id}
            type="button"
            className="card bf-series-row"
            data-on={on}
            aria-pressed={on}
            onClick={() => onPick(p.title)}
          >
            <span>{p.title}</span>
            {on ? <IconCheck size={14} /> : <small>{ago(p.created_at)}</small>}
          </button>
        )
      })}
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

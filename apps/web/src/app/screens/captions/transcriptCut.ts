/**
 * Editing by the transcript, in the subtitle editor.
 *
 * The words of every line, measured or estimated (see `cut.ts`), and which of them the edit
 * still plays. Selecting words and pressing Delete takes them out of the clips; the voice,
 * captions and timeline follow by themselves because they all place themselves from the clips.
 * Only on the lanes whose footage can be cut — a narration has no clips to cut. With them, the
 * clean-up (fillers and long pauses), and the clip edits the timeline's bar offers: split,
 * duplicate, move, delete.
 *
 * Every edit here is remembered for Undo as a `cut` step: the clips as they were, and the
 * captions it rewrote. The rules are pure functions in `cut.ts` and `model.ts`, tested there.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { ClipIn } from '@lumina/client'

import {
  DEAD_AIR,
  type DeadAirGap,
  type Span,
  type Spoken,
  captionsAfter,
  cleanupMarks,
  cleanupNote,
  cleanupOf,
  kept,
  savedMs,
  spansFor,
  spokenWords,
  without,
} from '../../cut'
import type { Studio } from '../../live'
import type { Playhead } from '../../playhead'
import type { HistoryOf } from './history'
import {
  type Placed,
  type Token,
  type WordPick,
  clipAt,
  duplicated,
  pickWords,
  placeIn,
  placedOf,
  splitAt,
  swapped,
} from './model'
import type { Step } from './Timeline'

const newId = () => Math.random().toString(36).slice(2, 10)

//: Where this browser keeps the creator's dead-air settings: a convenience for the next recap,
//: so a creator who likes a tighter cut sets it once. Storage can be missing or refuse (a
//: private window); the defaults are then used, and nothing else depends on it.
const GAP_KEY = 'lumina.deadAir'
function savedGap(): DeadAirGap {
  try {
    const raw = JSON.parse(window.localStorage.getItem(GAP_KEY) ?? 'null') as Partial<DeadAirGap> | null
    const ok = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n) && n >= 0
    if (raw && ok(raw.longerThanMs) && ok(raw.keepMs)) return { longerThanMs: raw.longerThanMs, keepMs: raw.keepMs }
  } catch {
    //: Unreadable or unavailable: the defaults.
  }
  return DEAD_AIR
}

export function useTranscriptCut({
  s,
  own,
  placed,
  clipNow,
  narrating,
  recapSilent,
  history,
  head,
  seek,
}: {
  s: Studio
  /** The project's own upload. */
  own: string | null
  placed: Placed[] | null
  /** The clip playing: what the bar's edits act on when none is chosen. */
  clipNow: Placed | null
  narrating: boolean
  /** On a recap, where its voice is silent (see `cleanupOf`); null on any other lane. */
  recapSilent: Span[] | null
  history: HistoryOf<Step>
  head: Playhead
  seek: (ms: number) => void
}) {
  const clips = s.sequence?.clips ?? null
  const canCut = Boolean(clips && clips.length && !narrating)
  const spoken = useMemo(
    () => (canCut ? spokenWords(s.scenes, own, s.sourceLanguage ?? s.planLanguage) : []),
    [canCut, s.scenes, own, s.sourceLanguage, s.planLanguage],
  )
  const cutIds = useMemo(
    () => new Set(clips ? spoken.filter((w) => !kept(w, clips)).map((w) => w.id) : []),
    [spoken, clips],
  )
  const [picked, setPickedWords] = useState<ReadonlySet<string>>(() => new Set())
  //: The phone's "Translate as…" was tapped: the selection panel opens with the spelling box
  //: open, one tap to typing. Over once the selection changes or goes.
  const [naming, setNaming] = useState(false)
  useEffect(() => setNaming(false), [picked])
  const wordAnchor = useRef<string | null>(null)
  //: What the last edit did, said for a few seconds.
  const [cutNote, setCutNote] = useState<string | null>(null)
  useEffect(() => {
    if (!cutNote) return
    const t = window.setTimeout(() => setCutNote(null), 5000)
    return () => window.clearTimeout(t)
  }, [cutNote])

  /** Each line's words as tokens, kept stable while nothing about them changes so the
   *  memoised rows do not redraw on every tick of the playhead. */
  const tokens = useMemo(() => {
    const out = new Map<string, Token[]>()
    for (const w of spoken) {
      const list = out.get(w.sceneId) ?? []
      list.push({
        id: w.id,
        text: w.text,
        cut: cutIds.has(w.id),
        picked: picked.has(w.id),
        filler: w.filler && !cutIds.has(w.id),
        timed: w.timed,
      })
      out.set(w.sceneId, list)
    }
    return out
  }, [spoken, cutIds, picked])

  /** Where a stretch of an upload plays in the finished video, if it still does. */
  const playsAt = (asset: string, startMs: number, endMs: number) =>
    placed ? (placeIn(placed, asset, startMs, endMs)[0]?.span[0] ?? null) : startMs

  const pickWord = useCallback(
    (id: string, how: WordPick) => {
      if (cutIds.has(id)) return
      setPickedWords((was) => {
        const next = pickWords(was, spoken, cutIds, wordAnchor.current, id, how)
        wordAnchor.current = next.anchor
        return next.picked
      })
    },
    [spoken, cutIds],
  )
  //: Read by the rows through a ref, so a memoised row is not redrawn when these change.
  const wordActs = useRef({ pick: pickWord, seekWord: (_id: string) => {} })
  wordActs.current = {
    pick: pickWord,
    seekWord: (id: string) => {
      const w = spoken.find((x) => x.id === id)
      const ms = w ? playsAt(w.asset, w.startMs, w.endMs) : null
      if (ms != null) seek(ms + 20)
    },
  }

  const remember = (texts: [string, string][] = []) => {
    if (!clips) return
    history.record({ kind: 'cut', clips: clips.map((c) => ({ ...c })), texts })
  }
  //: Only a caption in the language it was said in follows the words — see `captionsAfter`.
  const sameLanguage = !(s.sourceLanguage && s.sourceLanguage !== s.planLanguage)
  /** Take stretches out of the edit, remembering how it was so Undo can put it back. */
  const takeOut = (spans: Span[], note: string) => {
    if (!clips || !spans.length) return
    const next = without(clips, spans)
    if (!next.length) {
      setCutNote('That would cut the whole video — keep at least one moment.')
      return
    }
    const words = captionsAfter(s.scenes, spoken, clips, next, sameLanguage)
    remember(words.undo)
    s.setSequence(next)
    for (const [id, text] of words.edits) s.setCaptionText(id, text)
    setPickedWords(new Set())
    setCutNote(note)
  }
  /** Put a cut back, returning how things are now — what the other of Undo and Redo restores. */
  const restoreCut = (step: Extract<Step, { kind: 'cut' }>): Step | null => {
    if (!clips) return null
    const texts: [string, string][] = step.texts.map(([id]) => [id, s.scenes.find((x) => x.id === id)?.line ?? ''])
    s.setSequence(step.clips)
    for (const [id, text] of step.texts) s.setCaptionText(id, text)
    return { kind: 'cut', clips: clips.map((c) => ({ ...c })), texts }
  }

  const pickedWords: Spoken[] = spoken.filter((w) => picked.has(w.id))
  /** Edits from the clip strip go through here, so ⌘Z undoes them as it undoes a cut. */
  const editClips = (next: ClipIn[]) => {
    remember()
    s.setSequence(next)
  }
  const pickedMs = clips ? savedMs(clips, spansFor(spoken, picked)) : 0
  const cutPicked = () => {
    if (!pickedWords.length) return
    takeOut(spansFor(spoken, picked), `Cut ${(pickedMs / 1000).toFixed(1)} s`)
  }

  //: The ones the creator chose to keep, by the chip's tick: Remove leaves them in.
  const [keepClean, setKeepClean] = useState<ReadonlySet<string>>(() => new Set())
  //: A recap's: the shortest silence cut, and the breath left each side — the card's sliders.
  const [gap, setGapState] = useState<DeadAirGap>(savedGap)
  const setGap = useCallback((next: DeadAirGap) => {
    setGapState(next)
    try {
      window.localStorage.setItem(GAP_KEY, JSON.stringify(next))
    } catch {
      //: Not kept for next time; this visit still uses it.
    }
  }, [])
  const found = useMemo(
    () => cleanupOf(spoken, cutIds, clips, recapSilent, keepClean, gap),
    [spoken, cutIds, clips, recapSilent, keepClean, gap],
  )
  const cleanupMs = clips && found.spans.length ? savedMs(clips, found.spans) : 0
  const toggleKeep = (key: string) =>
    setKeepClean((was) => {
      const next = new Set(was)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  const cleanup = {
    fillers: found.fillers.length,
    pauses: found.pauses.length,
    found: found.foundFillers.length + found.foundPauses.length,
    kept: keepClean,
    ms: cleanupMs,
    canRemove: found.spans.length > 0,
    marks: () => cleanupMarks(found.foundFillers, found.foundPauses, playsAt),
    toggle: toggleKeep,
    //: A recap's are where its voice stops, not pauses in speech — said so on the card.
    recap: recapSilent !== null,
    gap,
    setGap,
    remove: () =>
      takeOut(
        found.spans,
        recapSilent
          ? `Removed ${found.pauses.length} ${found.pauses.length === 1 ? 'silence' : 'silences'} · ${(cleanupMs / 1000).toFixed(1)} s`
          : cleanupNote(found.fillers.length, found.pauses.length, cleanupMs),
      ),
  }

  /*
   * The clip the timeline's buttons act on: the one last pressed, or else the one playing.
   * Held here rather than in the clip lane, because the buttons that act on it — Cut,
   * Duplicate, move — sit in the timeline's toolbar, above every lane.
   */
  const [chosenClip, setChosenClip] = useState<string | null>(null)
  const clipIndexNow = clips
    ? clips.findIndex((c) => c.id === (chosenClip && clips.some((x) => x.id === chosenClip) ? chosenClip : clipNow?.id))
    : -1
  /** The clip in play again, straight after itself — the same stretch shown twice. */
  const duplicateClip = () => {
    if (!clips || clipIndexNow < 0) return
    const id = newId()
    remember()
    s.setSequence(duplicated(clips, clipIndexNow, id))
    setChosenClip(id)
    setCutNote(`Duplicated clip ${clipIndexNow + 1}`)
  }
  const deleteClip = () => {
    if (!clips || clipIndexNow < 0 || clips.length < 2) return
    remember()
    s.setSequence(clips.filter((_, k) => k !== clipIndexNow))
    setChosenClip(null)
    setCutNote(`Deleted clip ${clipIndexNow + 1}`)
  }
  const moveClip = (by: -1 | 1) => {
    const j = clipIndexNow + by
    if (!clips || clipIndexNow < 0 || j < 0 || j >= clips.length) return
    const next = swapped(clips, clipIndexNow, j)
    remember()
    s.setSequence(next)
    window.setTimeout(() => seek(placedOf(next)[j]!.at), 60)
  }
  /** The timeline's Cut: the words picked in the transcript, or else the chosen clip. */
  const cutSelection = () => (picked.size ? cutPicked() : deleteClip())
  /** Split the clip under the playhead, as the clip strip's own button does. */
  const splitHere = () => {
    if (!clips || !placed) return
    const hit = clipAt(placed, head.get())
    if (!hit) return
    const next = splitAt(placed, hit.index, hit.src, newId())
    if (!next) return
    remember()
    s.setSequence(next)
    setCutNote('Split at the playhead')
  }

  return {
    clips,
    canCut,
    spoken,
    cutIds,
    picked,
    setPickedWords,
    naming,
    setNaming,
    cutNote,
    setCutNote,
    tokens,
    wordActs,
    pickedWords,
    pickedMs,
    cutPicked,
    editClips,
    //: For an edit made elsewhere — joining another video — so Undo takes it back too.
    remember,
    restoreCut,
    cleanup,
    chosenClip,
    setChosenClip,
    clipIndexNow,
    duplicateClip,
    deleteClip,
    moveClip,
    cutSelection,
    splitHere,
  }
}

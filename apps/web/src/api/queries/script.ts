/**
 * The script studio: timing, beats, hooks, rewrites, post copy and asking about a script.
 */
import { useMutation, useQuery } from '@tanstack/react-query'

import type { BeatsOut, Hooks, PostCopy, Timing } from '@lumina/client'
import {
  scriptAsk,
  scriptBeats,
  scriptHooks,
  scriptPostCopy,
  scriptReadTiming,
  scriptRewrite,
} from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

/**
 * Read-aloud length.
 *
 * Debounced by the caller, not here: this is arithmetic over the language pack's reading
 * speed with no model call behind it, so the only reason to debounce is the round trip.
 */
export function useTiming(text: string, language: string, targetMs: number) {
  return useQuery({
    queryKey: ['timing', text, language, targetMs],
    enabled: text.trim().length > 0,
    queryFn: async () =>
      as<Timing>(
        (
          await scriptReadTiming({
            body: { text, language, target_ms: targetMs },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

export function useBeats(text: string, language: string, targetMs: number) {
  return useQuery({
    queryKey: ['beats', text, language, targetMs],
    enabled: text.trim().length > 0,
    queryFn: async () =>
      as<BeatsOut>(
        (await scriptBeats({ body: { text, language, target_ms: targetMs }, throwOnError: true }))
          .data,
      ),
  })
}

export function useHooks() {
  return useMutation({
    mutationFn: async (body: { text: string; language?: string }) =>
      as<Hooks>((await scriptHooks({ body, throwOnError: true })).data),
    //: The hooks panel says why there are none, with a way to ask again.
    meta: INLINE,
  })
}

export function useRewrite() {
  return useMutation({
    mutationFn: async (body: { line: string; operation: string; language?: string }) =>
      as<{ line: string }>((await scriptRewrite({ body, throwOnError: true })).data),
  })
}

/**
 * Post copy, per platform.
 *
 * A query rather than a mutation even though it POSTs: it is a read of "what should this
 * video's caption be", it has no side effect, and the Deliver screen wants it cached for as
 * long as the script has not changed. Keyed by the script so an edit invalidates it.
 */
export function usePostCopy(
  title: string,
  script: string,
  language: string,
  round = 0,
  context: { texts?: string[]; kind?: string } = {},
) {
  const texts = context.texts ?? []
  const kind = context.kind ?? ''
  return useQuery({
    //: `round` asks for another draft of the same video: a new key, so a new answer, and the
    //: drafts before it stay cached to go back to.
    queryKey: ['post-copy', title, script, language, round, texts, kind],
    enabled: script.trim().length > 0,
    staleTime: Infinity,
    queryFn: async () =>
      as<PostCopy[]>(
        (
          await scriptPostCopy({
            body: { title, script, language, texts, kind },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/**
 * A change to the whole script, asked for in the creator's own words.
 *
 * Free, and it touches nothing on the server: the answer is the script as it would read, for
 * the Script screen to put in place (and take back). Inline, because the reason it fails —
 * the writing model is not configured — is a sentence for under the box, not a toast.
 */
export function useAskScript() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: {
      beats: { kind: string; text: string }[]
      instruction: string
      language?: string
      target_ms?: number
    }) =>
      as<{ beats: { kind: string; text: string }[]; said?: string }>(
        (await scriptAsk({ body, throwOnError: true })).data,
      ),
  })
}

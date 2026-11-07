/**
 * Create → Talking avatar (`lumina.api.routers.avatar`): what saying the words on camera costs,
 * and the clip made. The clip as it lands is `useOneClip`.
 */
import { useMutation, useQuery } from '@tanstack/react-query'

import type { CreationOut, ScriptQuoteOut, TalkingIn, TalkingQuoteIn } from '@lumina/client'
import { avatarMake, avatarQuote } from '@lumina/client'

import '../client'
import { INLINE, as } from './_shared'

/** The price and length of the words as said; nothing is asked while there are none. */
export function useAvatarQuote(body: TalkingQuoteIn | null) {
  return useQuery({
    queryKey: ['avatar-quote', body?.words ?? '', body?.voice_id ?? '', body?.language ?? ''],
    enabled: Boolean(body?.words.trim()),
    retry: false,
    staleTime: 60_000,
    queryFn: async () =>
      as<ScriptQuoteOut>((await avatarQuote({ body: body!, throwOnError: true })).data),
  })
}

export function useMakeAvatar() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: TalkingIn) =>
      as<CreationOut>((await avatarMake({ body, throwOnError: true })).data),
  })
}

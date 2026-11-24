/**
 * Who is signed in, their channel, and their account.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  AccountOut,
  ChannelOut,
  CheckOut,
  PacksOut,
  PaymentIn,
  PaymentOut,
  ProviderOut,
  SessionOut,
  StartOut,
} from '@lumina/client'
import {
  paymentsMine,
  paymentsPacks,
  paymentsPay,
  authProviders,
  authSignIn,
  authTelegramCheck,
  authTelegramLink,
  authTelegramStart,
  authSignUp,
  authWhoami,
  channelEditChannel,
  channelGetChannel,
  accountAccount,
  accountEditAccount,
  accountChangePassword,
  accountDeleteAccount,
  accountLink,
  accountUnlink,
  adminGiveCredits,
} from '@lumina/client'

import '../client'
import { currentToken, hasToken, setToken } from '../client'
import { isNetworkError, isSignedOut } from '../errors'
import { markSessionEnded } from '../signals'
import { INLINE, as, keys } from './_shared'

/**
 * Who is signed in.
 *
 * The one query allowed to decide that the session is over, and only on the server's word:
 * a 401 that says so. Any other failure — offline, a 502 while the API restarts — leaves the
 * last answer standing, so a creator is not dropped onto the sign-in form by a blip.
 *
 * The token is compared with the one the request was sent with before anything is cleared.
 * Otherwise a check that left before a fresh sign-in, and came back refused after it, would
 * throw away the session that had just been made.
 */
export function useSession() {
  const qc = useQueryClient()
  return useQuery({
    queryKey: keys.session,
    enabled: hasToken,
    //: Twice more, only when the server could not be reached: a refusal will not change.
    retry: (n, e) => n < 2 && isNetworkError(e),
    queryFn: async () => {
      const sent = currentToken()
      try {
        return as<SessionOut>((await authWhoami({ throwOnError: true })).data)
      } catch (e) {
        if (sent && isSignedOut(e) && currentToken() === sent) {
          setToken(null)
          markSessionEnded()
          //: After this query has settled, not from inside its own fetch.
          setTimeout(() => qc.clear(), 0)
        }
        throw e
      }
    },
  })
}

/**
 * What both auth calls do once they succeed.
 *
 * The token is stored *before* invalidating, or every refetch fires without the header and
 * comes back 401 — which reads as a failed sign-in rather than as an ordering mistake.
 */
function onSignedIn(qc: ReturnType<typeof useQueryClient>) {
  return (session: SessionOut) => {
    setToken(session.token)
    qc.invalidateQueries()
  }
}

export function useSignUp() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: {
      email: string
      password: string
      display_name?: string
      language?: string
    }) => as<SessionOut>((await authSignUp({ body, throwOnError: true })).data),
    onSuccess: onSignedIn(qc),
    //: Under the form, in the server's words — see `Auth`.
    meta: INLINE,
  })
}

export function useSignIn() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: { email: string; password: string }) =>
      as<SessionOut>((await authSignIn({ body, throwOnError: true })).data),
    onSuccess: onSignedIn(qc),
    meta: INLINE,
  })
}

export function useSignOut() {
  const qc = useQueryClient()
  return () => {
    setToken(null)
    qc.clear()
  }
}

/**
 * Which sign-in providers this server can actually use.
 *
 * Cached for the session: it changes when the deployment changes, not while someone is
 * looking at the screen. Unconfigured ones come back too, so the button can be shown greyed
 * with a reason rather than silently missing.
 */
export function useProviders() {
  return useQuery({
    queryKey: ['providers'],
    staleTime: Infinity,
    retry: false,
    queryFn: async () => as<ProviderOut[]>((await authProviders({ throwOnError: true })).data),
  })
}

/**
 * Begin "Continue with Telegram": a t.me link (and its QR code) to open, and the code and secret
 * to ask about it with. `join` joins Telegram to the signed-in account instead of signing in.
 */
export function useTelegramStart(join: boolean) {
  return useMutation({
    meta: INLINE,
    mutationFn: async () =>
      as<StartOut>(
        (await (join ? authTelegramLink : authTelegramStart)({ throwOnError: true })).data,
      ),
  })
}

/** Whether Yes was pressed in Telegram: asked every couple of seconds until it is decided. */
export function useTelegramCheck(started: StartOut | undefined) {
  return useQuery({
    queryKey: ['telegram', started?.code],
    enabled: !!started,
    retry: false,
    gcTime: 0,
    refetchInterval: (q) => {
      const state = q.state.data?.state
      return !state || state === 'waiting' || state === 'asked'
        ? (started?.every_ms ?? 2000)
        : false
    },
    //: The person is in Telegram while this runs, so this tab is usually in the background.
    refetchIntervalInBackground: true,
    queryFn: async () =>
      as<CheckOut>(
        (
          await authTelegramCheck({
            body: { code: started!.code, secret: started!.secret },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** A Telegram sign-in finished: the session it brought, used like any other. */
export function useTelegramSignedIn() {
  return onSignedIn(useQueryClient())
}

export function useChannel() {
  return useQuery({
    queryKey: keys.channel,
    enabled: hasToken,
    queryFn: async () => as<ChannelOut>((await channelGetChannel({ throwOnError: true })).data),
  })
}

/** `inline` where the screen catches the save and says why itself (the voice recording). */
/**
 * `fromProject`: the video being edited, when the kit is changed from inside its editor. The
 * server counts the change as work on that video, so it comes first on Home.
 */
export function useEditChannel({
  inline = false,
  fromProject = null,
}: { inline?: boolean; fromProject?: string | null } = {}) {
  const qc = useQueryClient()
  return useMutation({
    meta: { inline },
    mutationFn: async (body: {
      name?: string
      language?: string
      voice_profile_asset_id?: string | null
      logo_asset_id?: string | null
      identity?: Record<string, unknown>
    }) =>
      as<ChannelOut>(
        (
          await channelEditChannel({
            body: fromProject ? { ...body, from_project: fromProject } : body,
            throwOnError: true,
          })
        ).data,
      ),
    // Optimistic: a caption dropped on the preview has to stay where it was dropped, not jump
    // back for the length of a save and a refetch. `identity` merges, as the server merges it.
    onMutate: async (body) => {
      await qc.cancelQueries({ queryKey: keys.channel })
      const before = qc.getQueryData<ChannelOut>(keys.channel)
      qc.setQueryData<ChannelOut>(keys.channel, (c) =>
        c
          ? {
              ...c,
              ...body,
              identity: body.identity ? { ...(c.identity ?? {}), ...body.identity } : c.identity,
            }
          : c,
      )
      return { before }
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.before) qc.setQueryData(keys.channel, ctx.before)
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: keys.channel })
      //: The video it was made from is now the last worked on.
      if (fromProject) void qc.invalidateQueries({ queryKey: keys.projects })
    },
  })
}

const accountKey = ['account'] as const

/** How this account signs in, which providers could be added, and whether it is an admin. */
export function useAccount() {
  return useQuery({
    queryKey: accountKey,
    queryFn: async () => as<AccountOut>((await accountAccount({ throwOnError: true })).data),
    staleTime: 60_000,
  })
}

/**
 * A new name or picture. The session carries both, so the top bar and Home change with it.
 * Inline: a refused picture is said beside it, not as a toast.
 */
export function useEditAccount() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { display_name?: string; avatar_asset_id?: string | null }) =>
      as<AccountOut>((await accountEditAccount({ body, throwOnError: true })).data),
    onSuccess: (a) => {
      qc.setQueryData(accountKey, a)
      qc.setQueryData<SessionOut>(keys.session, (s) =>
        s ? { ...s, display_name: a.display_name, avatar_asset_id: a.avatar_asset_id } : s,
      )
    },
  })
}

/** A new password. Inline: a wrong current password is said under the field, not as a toast. */
export function useChangePassword() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { current?: string; new: string }) => {
      await accountChangePassword({ body, throwOnError: true })
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: accountKey }),
  })
}

/** Join a provider: the server mints the signed state, then the browser goes there. */
export function useLinkProvider() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (provider: string) => {
      const next = `${window.location.origin}${window.location.pathname}`
      const r = await accountLink({ path: { provider }, query: { next }, throwOnError: true })
      window.location.assign(as<{ url: string }>(r.data).url)
    },
  })
}

export function useUnlinkProvider() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (provider: string) => {
      await accountUnlink({ path: { provider }, throwOnError: true })
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: accountKey }),
  })
}

/** Delete the account. The caller signs out on success: the session no longer has an owner. */
export function useDeleteAccount() {
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { email: string; password?: string }) => {
      await accountDeleteAccount({ body, throwOnError: true })
    },
  })
}

/** An admin giving an account credits, by its email. */
export function useGiveCredits() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: { email: string; amount: number; reason: string }) =>
      as<{ email: string; balance: number }>(
        (await adminGiveCredits({ body, throwOnError: true })).data,
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: keys.session })
      void qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

const PAYMENTS = ['payments'] as const

/** The credit packs and where to pay them (KBZPay); `kbzpay` is null while buying is closed. */
export function usePacks() {
  return useQuery({
    queryKey: [...PAYMENTS, 'packs'],
    queryFn: async () => as<PacksOut>((await paymentsPacks({ throwOnError: true })).data),
    staleTime: 10 * 60 * 1000,
  })
}

/** The creator's payments: asked about again every few seconds while one waits for the team,
 *  and the balance with them, so the credits appear the moment one is confirmed. */
export function usePayments() {
  const qc = useQueryClient()
  return useQuery({
    queryKey: PAYMENTS,
    enabled: hasToken,
    queryFn: async () => {
      const before = qc.getQueryData<PaymentOut[]>(PAYMENTS) ?? []
      const now = as<PaymentOut[]>((await paymentsMine({ throwOnError: true })).data)
      const waited = new Set(before.filter((p) => p.state === 'waiting').map((p) => p.id))
      if (now.some((p) => waited.has(p.id) && p.state !== 'waiting'))
        void qc.invalidateQueries({ queryKey: keys.credits })
      return now
    },
    refetchInterval: (q) =>
      (q.state.data as PaymentOut[] | undefined)?.some((p) => p.state === 'waiting')
        ? 15_000
        : false,
  })
}

/** A receipt sent to the team. */
export function usePay() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: PaymentIn) =>
      as<PaymentOut>((await paymentsPay({ body, throwOnError: true })).data),
    onSuccess: () => void qc.invalidateQueries({ queryKey: PAYMENTS }),
  })
}

/**
 * The creator's library of characters and places, and putting them into a video.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type {
  AdPriceOut,
  LibraryIn,
  LibraryEdit,
  LibraryItemOut,
  LibraryPriceOut,
} from '@lumina/client'
import {
  generateCast,
  generateCastPrice,
  libraryCreate,
  libraryDelete,
  libraryEdit,
  libraryListItems,
  libraryPrice,
} from '@lumina/client'

import '../client'
import { INLINE, as, keys } from './_shared'
import { useSceneMutation } from './scenes'

const LIBRARY = ['library'] as const

/** The creator's characters and places. Asked again every few seconds while one is drawn. */
export function useLibrary() {
  return useQuery({
    queryKey: LIBRARY,
    queryFn: async () =>
      as<LibraryItemOut[]>((await libraryListItems({ throwOnError: true })).data),
    refetchInterval: (q) =>
      (q.state.data as LibraryItemOut[] | undefined)?.some((x) => x.state === 'drawing')
        ? 3000
        : false,
  })
}

/** What drawing a character or a place holds, from words or from a photo. */
export function useLibraryPrice(kind: 'person' | 'place', photo: boolean) {
  return useQuery({
    queryKey: ['library', 'price', kind, photo],
    queryFn: async () =>
      as<LibraryPriceOut>(
        (await libraryPrice({ query: { kind, photo }, throwOnError: true })).data,
      ),
  })
}

export function useCreateLibraryItem() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (body: LibraryIn) =>
      as<LibraryItemOut>((await libraryCreate({ body, throwOnError: true })).data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: LIBRARY })
      qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

export function useEditLibraryItem() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (args: { id: string; body: LibraryEdit }) =>
      as<LibraryItemOut>(
        (await libraryEdit({ path: { item_id: args.id }, body: args.body, throwOnError: true }))
          .data,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: LIBRARY })
      qc.invalidateQueries({ queryKey: keys.credits })
    },
  })
}

export function useDeleteLibraryItem() {
  const qc = useQueryClient()
  return useMutation({
    meta: INLINE,
    mutationFn: async (id: string) =>
      (await libraryDelete({ path: { item_id: id }, throwOnError: true })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: LIBRARY }),
  })
}

/** How many scenes a cast change would draw in a video, and what that holds. */
export function useCastPrice(
  projectId: string | null,
  itemId: string | null,
  mode: 'add' | 'refresh',
  version: string,
) {
  return useQuery({
    queryKey: ['generate', 'cast-price', projectId, itemId, mode, version],
    enabled: Boolean(projectId && itemId),
    queryFn: async () =>
      as<AdPriceOut>(
        (
          await generateCastPrice({
            path: { project_id: projectId ?? '' },
            query: { item: itemId ?? '', mode },
            throwOnError: true,
          })
        ).data,
      ),
  })
}

/** Put a library character or place into a video, or redraw their scenes from a new picture. */
export function useCastApply(projectId: string | null) {
  return useSceneMutation(
    projectId,
    async (args: { itemId: string; mode: 'add' | 'refresh' }) =>
      as<AdPriceOut>(
        (
          await generateCast({
            path: { project_id: projectId ?? '' },
            body: { item_id: args.itemId, mode: args.mode },
            throwOnError: true,
          })
        ).data,
      ),
    { costs: true, inline: true },
  )
}

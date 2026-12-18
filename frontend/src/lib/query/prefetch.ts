"use client";

/**
 * Loads a page's data when someone points at or tabs to a link to it, so opening the page
 * shows it straight away instead of a skeleton.
 *
 *   const prefetch = usePrefetch();
 *   <Link href={…} {...prefetch(contactQuery(organizationId, contact.id))}>…</Link>
 *
 * Data fetched in the last PREFETCH_FRESH_MS is not fetched again, so moving the pointer over
 * a long list does not flood the server.
 */
import { useQueryClient, type FetchQueryOptions, type QueryKey } from "@tanstack/react-query";
import { useCallback } from "react";

export const PREFETCH_FRESH_MS = 30_000;

export function usePrefetch() {
  const queryClient = useQueryClient();
  return useCallback(
    <TData, TKey extends QueryKey>(options: FetchQueryOptions<TData, Error, TData, TKey>) => {
      const run = () => {
        void queryClient.prefetchQuery({ ...options, staleTime: PREFETCH_FRESH_MS });
      };
      return { onMouseEnter: run, onFocus: run, onTouchStart: run };
    },
    [queryClient],
  );
}

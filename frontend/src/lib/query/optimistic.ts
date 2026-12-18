/**
 * Optimistic updates: change the screen first, then tell the server.
 *
 * Pattern B, "via the cache" (status, read state, toggles, tags, reorder):
 *
 *   mutate(vars)
 *     │ onMutate:  cancel in-flight fetches of every affected key (so an old answer cannot
 *     │            overwrite the optimistic value), snapshot them, write the new value
 *     ▼
 *   screen updates now (< 0.1 s)
 *     │
 *     ├── server OK ─────► onSettled: refetch the affected keys once (the server has the last word)
 *     └── server error ──► onError: put every snapshot back + an error toast, then refetch
 *
 * Pattern A, "via the UI" (send a message, add a note): the list itself is not touched; the
 * screen renders the pending item from the mutation's variables with `usePendingMutations`.
 *
 * Live updates: while a mutation is pending, a "something changed" hint for the same area must
 * not refetch (the refetch would briefly show the old value). `shouldDeferRefetch` tells the
 * hint handler to skip; `onSettled` refetches once when the last mutation finishes.
 *
 * Never use this for risky actions (bulk runs, merges, removing people, security settings):
 * see the "never optimistic" list in docs/ui-revamp/roadmap.md.
 */
import {
  useMutation,
  useMutationState,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { notifyError } from "@/components/ui/toaster";
import { ApiError } from "@/lib/api/client";

/** One cache change: which queries (prefix match) and how to change their data. */
export type OptimisticChange = {
  queryKey: QueryKey;
  // Each query keeps its own data shape, so the updater receives `unknown` and must check it.
  // The full key of the matched query comes second (e.g. to read a list's filters from it).
  update: (data: unknown, queryKey: QueryKey) => unknown;
};

type Snapshot = Array<[QueryKey, unknown]>;

export const CONFLICT_MESSAGE = "Changed by someone else. Showing the latest.";

export type OptimisticMutationOptions<TData, TVariables> = {
  /** Groups related mutations: used by `shouldDeferRefetch` and to refetch only once. */
  mutationKey: QueryKey;
  mutationFn: (variables: TVariables) => Promise<TData>;
  /** The cache changes to apply before the server answers. */
  changes: (variables: TVariables) => OptimisticChange[];
  /** Keys to refetch when the mutation settles. Defaults to the keys in `changes`. */
  invalidate?: (variables: TVariables) => QueryKey[];
  /** Title of the error toast, e.g. "Could not mark as read". */
  errorTitle?: string;
  onSuccess?: (data: TData, variables: TVariables) => void;
  /** Mutations with the same scope run one after another (e.g. saving the same settings). */
  scope?: string;
};

export function useOptimisticMutation<TData, TVariables = void>({
  mutationKey,
  mutationFn,
  changes,
  invalidate,
  errorTitle,
  onSuccess,
  scope,
}: OptimisticMutationOptions<TData, TVariables>) {
  const queryClient = useQueryClient();
  // The error toast's Retry runs the same mutation again with the same variables.
  const mutateRef = useRef<(variables: TVariables) => void>(() => undefined);
  const mutation = useMutation<TData, Error, TVariables, { snapshot: Snapshot }>({
    mutationKey,
    mutationFn,
    scope: scope ? { id: scope } : undefined,
    onMutate: async (variables) => {
      const planned = changes(variables);
      await Promise.all(planned.map(({ queryKey }) => queryClient.cancelQueries({ queryKey })));
      const snapshot: Snapshot = [];
      for (const { queryKey, update } of planned) {
        for (const [key, data] of queryClient.getQueriesData({ queryKey })) {
          snapshot.push([key, data]);
          if (data !== undefined) queryClient.setQueryData(key, update(data, key));
        }
      }
      return { snapshot };
    },
    onError: (error, variables, context) => {
      for (const [key, data] of context?.snapshot ?? []) queryClient.setQueryData(key, data);
      if (error instanceof ApiError && error.status === 409) {
        notifyError(error, { title: CONFLICT_MESSAGE });
      } else {
        notifyError(error, { title: errorTitle, retry: () => mutateRef.current(variables) });
      }
    },
    onSuccess: (data, variables) => onSuccess?.(data, variables),
    onSettled: (_data, _error, variables) => {
      // Another mutation in the same group is still running: let the last one refetch, so the
      // screen does not jump back to a half-updated server state in between.
      if (queryClient.isMutating({ mutationKey }) > 1) return;
      const keys = invalidate?.(variables) ?? changes(variables).map((change) => change.queryKey);
      return Promise.all(keys.map((queryKey) => queryClient.invalidateQueries({ queryKey })));
    },
  });
  const { mutate } = mutation;
  useEffect(() => {
    mutateRef.current = mutate;
  }, [mutate]);
  return mutation;
}

/**
 * True while a mutation in this group is running. Live-update handlers call it before
 * refetching: the mutation's own `onSettled` refetches once it is done.
 */
export function shouldDeferRefetch(queryClient: QueryClient, mutationKey: QueryKey): boolean {
  return queryClient.isMutating({ mutationKey }) > 0;
}

/**
 * Pattern A: pending and failed mutations of a group, with their variables, so a list can show
 * "Sending…" items at once and keep failed ones with a Retry button.
 */
export function usePendingMutations<TVariables>(mutationKey: QueryKey) {
  return useMutationState({
    filters: {
      mutationKey,
      predicate: (m) => m.state.status === "pending" || m.state.status === "error",
    },
    select: (mutation) => ({
      variables: mutation.state.variables as TVariables,
      status: mutation.state.status,
      error: mutation.state.error,
      submittedAt: mutation.state.submittedAt,
    }),
  });
}

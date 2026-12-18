/**
 * Shared inbox data (Phase 6; optimistic changes and paging from UI revamp Phase 2).
 *
 * Every query key starts with the organization ID and then "inbox", so a live update can refresh
 * the whole inbox with one `invalidateQueries({ queryKey: [organizationId, "inbox"] })`.
 */
import {
  keepPreviousData,
  queryOptions,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
  type QueryKey,
} from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";
import { useOptimisticMutation, type OptimisticChange } from "@/lib/query/optimistic";

export type Conversation = Schemas["ConversationRead"];
export type ConversationStatus = Schemas["ConversationStatus"];
export type Message = Schemas["MessageRead"];
export type Note = Schemas["ConversationNoteRead"];
export type HistoryEvent = Schemas["ConversationEventRead"];
export type Media = Schemas["MediaRead"];
export type Template = Schemas["TemplateRead"];
export type StreamTicket = Schemas["StreamTicketRead"];

type Page<T> = { items: T[]; next_cursor?: string | null };

/** `assignee`: "me", "unassigned" or a user ID. Empty values are left out of the request. */
export type InboxFilters = {
  status?: ConversationStatus;
  teamId?: string;
  assignee?: string;
  unread?: boolean;
};

export type OutgoingContent =
  | { type: "text"; text: string }
  | { type: "template"; template_id: string; body_parameters: string[] }
  | { type: "media"; media_id: string; caption?: string };

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}`;
const conversationPath = (organizationId: string, conversationId: string) =>
  `${base(organizationId)}/conversations/${conversationId}`;

export const inboxKeys = {
  all: (id: string) => [id, "inbox"] as const,
  list: (id: string, filters: InboxFilters) => [id, "inbox", "list", filters] as const,
  conversation: (id: string, conversationId: string) =>
    [id, "inbox", "conversation", conversationId] as const,
  messages: (id: string, conversationId: string) =>
    [id, "inbox", "conversation", conversationId, "messages"] as const,
  notes: (id: string, conversationId: string) =>
    [id, "inbox", "conversation", conversationId, "notes"] as const,
  events: (id: string, conversationId: string) =>
    [id, "inbox", "conversation", conversationId, "events"] as const,
  templates: (id: string) => [id, "inbox", "templates"] as const,
  /** Every conversation change (status, assignee, team, read, automations) shares this key. */
  changes: (id: string) => [id, "inbox", "change"] as const,
  send: (id: string, conversationId: string) => [id, "inbox", "send", conversationId] as const,
  note: (id: string, conversationId: string) => [id, "inbox", "note", conversationId] as const,
};

/** If live updates stop working, the inbox still refreshes this often. */
export const FALLBACK_POLL_MS = 60_000;

/** Build `?a=1&b=2`, leaving out empty values. */
export function queryString(params: Record<string, string | number | boolean | undefined | null>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/** Rows fetched per page of the conversation list and of a conversation's messages. */
export const PAGE_SIZE = 50;

export type ConversationPages = InfiniteData<Page<Conversation>, string | null>;
export type MessagePages = InfiniteData<Page<Message>, string | null>;

/** Most recent activity first; `fetchNextPage` loads the next (older) page by cursor. */
export function useConversations(organizationId: string, filters: InboxFilters) {
  return useInfiniteQuery({
    queryKey: inboxKeys.list(organizationId, filters),
    queryFn: ({ pageParam }) =>
      apiFetch<Page<Conversation>>(
        `${base(organizationId)}/conversations${queryString({
          status: filters.status,
          team_id: filters.teamId,
          assignee: filters.assignee,
          unread: filters.unread ? true : undefined,
          limit: PAGE_SIZE,
          after: pageParam,
        })}`,
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    placeholderData: keepPreviousData,
    refetchInterval: FALLBACK_POLL_MS,
  });
}

/** One conversation. Shared by the inbox and by links that prefetch it. */
export const conversationQuery = (organizationId: string, conversationId: string) =>
  queryOptions({
    queryKey: inboxKeys.conversation(organizationId, conversationId),
    queryFn: () => apiFetch<Conversation>(conversationPath(organizationId, conversationId)),
  });

export function useConversation(organizationId: string, conversationId: string) {
  return useQuery({
    ...conversationQuery(organizationId, conversationId),
    refetchInterval: FALLBACK_POLL_MS,
  });
}

/** Newest first, page by page; `fetchNextPage` loads older messages. */
export function useMessages(organizationId: string, conversationId: string) {
  return useInfiniteQuery({
    queryKey: inboxKeys.messages(organizationId, conversationId),
    queryFn: ({ pageParam }) =>
      apiFetch<Page<Message>>(
        `${conversationPath(organizationId, conversationId)}/messages${queryString({
          limit: PAGE_SIZE,
          after: pageParam,
        })}`,
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: FALLBACK_POLL_MS,
  });
}

export function useNotes(organizationId: string, conversationId: string) {
  return useQuery({
    queryKey: inboxKeys.notes(organizationId, conversationId),
    queryFn: () =>
      apiFetch<Page<Note>>(`${conversationPath(organizationId, conversationId)}/notes?limit=100`),
  });
}

export function useHistory(organizationId: string, conversationId: string) {
  return useQuery({
    queryKey: inboxKeys.events(organizationId, conversationId),
    queryFn: () =>
      apiFetch<Page<HistoryEvent>>(
        `${conversationPath(organizationId, conversationId)}/events?limit=100`,
      ),
  });
}

/** Approved templates, for replying once the 24-hour window has closed. */
export function useReplyTemplates(organizationId: string) {
  return useQuery({
    queryKey: inboxKeys.templates(organizationId),
    queryFn: () =>
      apiFetch<Template[]>(`${base(organizationId)}/whatsapp/templates?template_status=APPROVED`),
    select: (templates) => templates.filter((template) => template.is_sendable),
    staleTime: 5 * 60_000,
  });
}

/**
 * Does a conversation still belong in a list with these filters? Used to drop a row from a
 * queue at once (resolved from "Open", assigned from "Unassigned"). The unread filter is left
 * out on purpose: opening a conversation marks it read, and the row you are reading should not
 * vanish from under you.
 */
export function matchesFilters(
  conversation: Conversation,
  filters: InboxFilters,
  myId: string,
): boolean {
  if (filters.status && conversation.status !== filters.status) return false;
  if (filters.teamId && conversation.team_id !== filters.teamId) return false;
  if (filters.assignee === "me") return conversation.assignee_user_id === myId;
  if (filters.assignee === "unassigned") return conversation.assignee_user_id === null;
  if (filters.assignee) return conversation.assignee_user_id === filters.assignee;
  return true;
}

function isConversation(data: unknown, conversationId: string): data is Conversation {
  return (
    typeof data === "object" &&
    data !== null &&
    "unread_count" in data &&
    (data as Conversation).id === conversationId
  );
}

function isConversationPages(data: unknown): data is ConversationPages {
  return typeof data === "object" && data !== null && "pages" in data;
}

/** Apply a change to one conversation in every page of a cached list. */
export function patchConversationPages(
  data: unknown,
  conversationId: string,
  patch: Partial<Conversation>,
  filters: InboxFilters,
  myId: string,
): unknown {
  if (!isConversationPages(data)) return data;
  return {
    ...data,
    pages: data.pages.map((page) => ({
      ...page,
      items: page.items
        .map((item) => (item.id === conversationId ? { ...item, ...patch } : item))
        .filter((item) => item.id !== conversationId || matchesFilters(item, filters, myId)),
    })),
  };
}

/** The same change to the open conversation and to every cached list. */
function conversationChanges(
  organizationId: string,
  conversationId: string,
  myId: string,
  patch: Partial<Conversation>,
): OptimisticChange[] {
  return [
    {
      // A prefix: it also matches the messages, notes and history below it, left untouched.
      queryKey: inboxKeys.conversation(organizationId, conversationId),
      update: (data) => (isConversation(data, conversationId) ? { ...data, ...patch } : data),
    },
    {
      queryKey: [organizationId, "inbox", "list"],
      update: (data, key: QueryKey) =>
        patchConversationPages(data, conversationId, patch, (key[3] ?? {}) as InboxFilters, myId),
    },
  ];
}

/** Put a message the server just accepted at the front of the newest page, once. */
export function insertMessage(
  data: MessagePages | undefined,
  message: Message,
): MessagePages | undefined {
  if (!data || !message.occurred_at || !message.content) return data;
  if (data.pages.some((page) => page.items.some((item) => item.id === message.id))) return data;
  const [first, ...rest] = data.pages;
  if (!first) return data;
  return { ...data, pages: [{ ...first, items: [message, ...first.items] }, ...rest] };
}

/** One send: what to post, its idempotency key, and the file to upload first, if any. */
export type SendRequest = { key: string; content: OutgoingContent; file?: File };

// Idempotency key → uploaded media ID, so retrying a failed send does not upload the file again
// (each upload can be sent once, and the retry must post exactly the same body).
const uploadedMedia = new Map<string, string>();

export function useConversationActions(
  organizationId: string,
  conversationId: string,
  myId: string,
) {
  const queryClient = useQueryClient();
  const path = conversationPath(organizationId, conversationId);
  const mutationKey = inboxKeys.changes(organizationId);

  function useChange<TVariables>(
    request: (variables: TVariables) => Promise<Conversation>,
    patch: (variables: TVariables) => Partial<Conversation>,
    errorTitle: string,
  ) {
    return useOptimisticMutation<Conversation, TVariables>({
      mutationKey,
      mutationFn: request,
      changes: (variables) =>
        conversationChanges(organizationId, conversationId, myId, patch(variables)),
      errorTitle,
    });
  }

  const refreshAfterSend = () =>
    Promise.all([
      queryClient.invalidateQueries({
        queryKey: inboxKeys.messages(organizationId, conversationId),
      }),
      queryClient.invalidateQueries({
        queryKey: inboxKeys.conversation(organizationId, conversationId),
        exact: true,
      }),
      queryClient.invalidateQueries({ queryKey: [organizationId, "inbox", "list"] }),
    ]);

  const upload = (file: File) =>
    apiFetch<Media>(`${base(organizationId)}/media${queryString({ filename: file.name })}`, {
      method: "POST",
      raw: file,
      contentType: file.type || "application/octet-stream",
    });

  return {
    setStatus: useChange(
      (status: ConversationStatus) =>
        apiFetch<Conversation>(`${path}/status`, { method: "PUT", json: { status } }),
      (status) => ({ status }),
      "Could not change the status",
    ),
    assign: useChange(
      ({ userId }: { userId: string | null; name: string | null }) =>
        apiFetch<Conversation>(`${path}/assignee`, {
          method: "PUT",
          json: { assignee_user_id: userId },
        }),
      ({ userId, name }) => ({ assignee_user_id: userId, assignee_name: name }),
      "Could not change the assignee",
    ),
    moveTeam: useChange(
      ({ teamId }: { teamId: string; name: string }) =>
        apiFetch<Conversation>(`${path}/team`, { method: "PUT", json: { team_id: teamId } }),
      ({ teamId, name }) => ({ team_id: teamId, team_name: name }),
      "Could not move the conversation",
    ),
    takeOver: useChange(
      () => apiFetch<Conversation>(`${path}/takeover`, { method: "POST" }),
      () => ({ automation_paused_at: new Date().toISOString() }),
      "Could not take over",
    ),
    resumeAutomation: useChange(
      () => apiFetch<Conversation>(`${path}/resume-automation`, { method: "POST" }),
      () => ({ automation_paused_at: null }),
      "Could not resume automations",
    ),
    markRead: useChange(
      () => apiFetch<Conversation>(`${path}/read`, { method: "POST" }),
      () => ({ unread_count: 0 }),
      "Could not mark as read",
    ),
    // Pattern A: the timeline shows pending notes and sends from the mutation state.
    addNote: useMutation({
      mutationKey: inboxKeys.note(organizationId, conversationId),
      mutationFn: (body: string) =>
        apiFetch<Note>(`${path}/notes`, { method: "POST", json: { body } }),
      onSuccess: (note) => {
        queryClient.setQueryData<Page<Note>>(
          inboxKeys.notes(organizationId, conversationId),
          (old) =>
            old && note?.id && !old.items.some((item) => item.id === note.id)
              ? { ...old, items: [note, ...old.items] }
              : old,
        );
        void queryClient.invalidateQueries({
          queryKey: inboxKeys.notes(organizationId, conversationId),
        });
      },
    }),
    send: useMutation({
      mutationKey: inboxKeys.send(organizationId, conversationId),
      mutationFn: async ({ key, content, file }: SendRequest) => {
        let body = content;
        if (file && content.type === "media") {
          let mediaId = uploadedMedia.get(key);
          if (!mediaId) {
            mediaId = (await upload(file)).id;
            uploadedMedia.set(key, mediaId);
          }
          body = { ...content, media_id: mediaId };
        }
        // The same key on a retry, so the server never sends the message twice.
        return apiFetch<Message>(`${path}/messages`, {
          method: "POST",
          json: { message: body },
          idempotencyKey: key,
        });
      },
      onSuccess: (message, { key }) => {
        uploadedMedia.delete(key);
        // Show the server's copy at once, so the pending bubble hands over without a gap.
        queryClient.setQueryData<MessagePages>(
          inboxKeys.messages(organizationId, conversationId),
          (old) => insertMessage(old, message),
        );
        void refreshAfterSend();
      },
    }),
  };
}

export type ConversationActions = ReturnType<typeof useConversationActions>;

export function requestStreamTicket(organizationId: string) {
  return apiFetch<StreamTicket>(`${base(organizationId)}/inbox/stream-tickets`, {
    method: "POST",
  });
}

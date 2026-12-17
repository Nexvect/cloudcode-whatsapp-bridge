/**
 * Shared inbox data (Phase 6).
 *
 * Every query key starts with the organization ID and then "inbox", so a live update can refresh
 * the whole inbox with one `invalidateQueries({ queryKey: [organizationId, "inbox"] })`.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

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

export function useConversations(organizationId: string, filters: InboxFilters) {
  return useQuery({
    queryKey: inboxKeys.list(organizationId, filters),
    queryFn: () =>
      apiFetch<Page<Conversation>>(
        `${base(organizationId)}/conversations${queryString({
          status: filters.status,
          team_id: filters.teamId,
          assignee: filters.assignee,
          unread: filters.unread ? true : undefined,
          limit: 100,
        })}`,
      ),
    placeholderData: keepPreviousData,
    refetchInterval: FALLBACK_POLL_MS,
  });
}

export function useConversation(organizationId: string, conversationId: string) {
  return useQuery({
    queryKey: inboxKeys.conversation(organizationId, conversationId),
    queryFn: () => apiFetch<Conversation>(conversationPath(organizationId, conversationId)),
    refetchInterval: FALLBACK_POLL_MS,
  });
}

export function useMessages(organizationId: string, conversationId: string) {
  return useQuery({
    queryKey: inboxKeys.messages(organizationId, conversationId),
    queryFn: () =>
      apiFetch<Page<Message>>(
        `${conversationPath(organizationId, conversationId)}/messages?limit=100`,
      ),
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

export function useConversationActions(organizationId: string, conversationId: string) {
  const queryClient = useQueryClient();
  const path = conversationPath(organizationId, conversationId);
  // The server also sends a live hint, but refresh at once so this tab never waits for it.
  const refresh = () => queryClient.invalidateQueries({ queryKey: inboxKeys.all(organizationId) });

  return {
    setStatus: useMutation({
      mutationFn: (status: ConversationStatus) =>
        apiFetch<Conversation>(`${path}/status`, { method: "PUT", json: { status } }),
      onSuccess: refresh,
    }),
    assign: useMutation({
      mutationFn: (assigneeUserId: string | null) =>
        apiFetch<Conversation>(`${path}/assignee`, {
          method: "PUT",
          json: { assignee_user_id: assigneeUserId },
        }),
      onSuccess: refresh,
    }),
    moveTeam: useMutation({
      mutationFn: (teamId: string) =>
        apiFetch<Conversation>(`${path}/team`, { method: "PUT", json: { team_id: teamId } }),
      onSuccess: refresh,
    }),
    takeOver: useMutation({
      mutationFn: () => apiFetch<Conversation>(`${path}/takeover`, { method: "POST" }),
      onSuccess: refresh,
    }),
    resumeAutomation: useMutation({
      mutationFn: () => apiFetch<Conversation>(`${path}/resume-automation`, { method: "POST" }),
      onSuccess: refresh,
    }),
    markRead: useMutation({
      mutationFn: () => apiFetch<Conversation>(`${path}/read`, { method: "POST" }),
      onSuccess: refresh,
    }),
    addNote: useMutation({
      mutationFn: (body: string) =>
        apiFetch<Note>(`${path}/notes`, { method: "POST", json: { body } }),
      onSuccess: refresh,
    }),
    send: useMutation({
      // One key per send, so a retried request after a network blip is not sent twice.
      mutationFn: ({ content, key }: { content: OutgoingContent; key: string }) =>
        apiFetch<Message>(`${path}/messages`, {
          method: "POST",
          json: { message: content },
          idempotencyKey: key,
        }),
      onSuccess: refresh,
    }),
    upload: useMutation({
      mutationFn: (file: File) =>
        apiFetch<Media>(`${base(organizationId)}/media${queryString({ filename: file.name })}`, {
          method: "POST",
          raw: file,
          contentType: file.type || "application/octet-stream",
        }),
    }),
  };
}

export function requestStreamTicket(organizationId: string) {
  return apiFetch<StreamTicket>(`${base(organizationId)}/inbox/stream-tickets`, {
    method: "POST",
  });
}

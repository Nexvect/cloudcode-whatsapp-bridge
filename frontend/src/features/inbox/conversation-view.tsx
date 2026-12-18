"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { Button, FormError, SelectField } from "@/components/ui/form";
import { Loading } from "@/components/ui/page";
import {
  useConversation,
  useConversationActions,
  useHistory,
  useMessages,
  useNotes,
  useReplyTemplates,
  type Conversation,
  type ConversationStatus,
  type OutgoingContent,
} from "@/features/inbox/api";
import {
  buildTimeline,
  deliveryLabel,
  describeEvent,
  formatTime,
  messageText,
  templateBodyParameters,
  type TimelineItem,
} from "@/features/inbox/timeline";
import { useTeamMembers, useTeams } from "@/features/settings/api";
import { useAuth } from "@/lib/auth/auth-provider";

type Actions = ReturnType<typeof useConversationActions>;

export function ConversationView({
  organizationId,
  conversationId,
}: {
  organizationId: string;
  conversationId: string;
}) {
  const conversation = useConversation(organizationId, conversationId);
  const messages = useMessages(organizationId, conversationId);
  const notes = useNotes(organizationId, conversationId);
  const history = useHistory(organizationId, conversationId);
  const actions = useConversationActions(organizationId, conversationId);

  // Opening a conversation with unread messages marks it read (shared by the whole team).
  const unread = conversation.data?.unread_count ?? 0;
  const markRead = actions.markRead.mutate;
  const markedFor = useRef<string | null>(null);
  useEffect(() => {
    if (unread > 0 && markedFor.current !== conversationId) {
      markedFor.current = conversationId;
      markRead();
    }
  }, [unread, conversationId, markRead]);

  if (conversation.isPending) return <Loading />;
  if (conversation.isError) return <FormError error={conversation.error} />;
  const data = conversation.data;

  const timeline = buildTimeline(
    messages.data?.items ?? [],
    notes.data?.items ?? [],
    history.data?.items ?? [],
  );

  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_18rem]">
      <div className="border-line bg-surface space-y-3 rounded border p-4">
        <ConversationHeader organizationId={organizationId} conversation={data} actions={actions} />
        {messages.isError && <FormError error={messages.error} />}
        <Timeline items={timeline} />
        <Composer organizationId={organizationId} conversation={data} actions={actions} />
        <NoteForm actions={actions} />
      </div>
      <ContactPanel conversation={data} />
    </div>
  );
}

/* ── Header: status, assignment, team, automations ──────────────────────── */

function ConversationHeader({
  organizationId,
  conversation,
  actions,
}: {
  organizationId: string;
  conversation: Conversation;
  actions: Actions;
}) {
  const { can, me } = useAuth();
  const myId = me?.user.id ?? "";
  const isAdmin = can("inbox.supervise");
  const teamMembers = useTeamMembers(organizationId, conversation.team_id ?? "");
  const teams = useTeams(organizationId);
  const managesTeam =
    teamMembers.data?.some((member) => member.user_id === myId && member.role === "manager") ??
    false;
  const canAssignOthers = isAdmin || managesTeam;
  const canMoveTeam = isAdmin || managesTeam;
  const mine = conversation.assignee_user_id === myId;
  const busy = Object.values(actions).some((mutation) => mutation.isPending);
  const error = [
    actions.setStatus,
    actions.assign,
    actions.moveTeam,
    actions.takeOver,
    actions.resumeAutomation,
  ].find((mutation) => mutation.isError)?.error;

  return (
    <div className="border-line-subtle space-y-2 border-b pb-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-lg font-semibold">
          {conversation.customer?.profile_name ||
            conversation.customer?.identifier_value ||
            "Unknown customer"}
        </h2>
        {(["open", "pending", "resolved"] as ConversationStatus[]).map((status) => (
          <Button
            key={status}
            variant={conversation.status === status ? "primary" : "secondary"}
            disabled={busy || conversation.status === status}
            onClick={() => actions.setStatus.mutate(status)}
          >
            {status === "open" ? "Open" : status === "pending" ? "Pending" : "Resolve"}
          </Button>
        ))}
      </div>

      <div className="flex flex-wrap items-end gap-3 text-sm">
        <span>
          Team: <strong>{conversation.team_name ?? "None (admins only)"}</strong>
        </span>
        <span>
          Assignee: <strong>{conversation.assignee_name ?? "Unassigned"}</strong>
        </span>
        {!canAssignOthers && conversation.assignee_user_id === null && (
          <Button variant="secondary" disabled={busy} onClick={() => actions.assign.mutate(myId)}>
            Take it
          </Button>
        )}
        {!canAssignOthers && mine && (
          <Button variant="secondary" disabled={busy} onClick={() => actions.assign.mutate(null)}>
            Give back
          </Button>
        )}
        {canAssignOthers && conversation.team_id !== null && (
          <SelectField
            label="Assign to"
            value={conversation.assignee_user_id ?? ""}
            disabled={busy}
            onChange={(event) => actions.assign.mutate(event.target.value || null)}
          >
            <option value="">Nobody</option>
            {teamMembers.data?.map((member) => (
              <option key={member.user_id} value={member.user_id}>
                {member.full_name}
              </option>
            ))}
          </SelectField>
        )}
        {canMoveTeam && (
          <SelectField
            label="Move to team"
            value={conversation.team_id ?? ""}
            disabled={busy}
            onChange={(event) => event.target.value && actions.moveTeam.mutate(event.target.value)}
          >
            {conversation.team_id === null && <option value="">Choose a team</option>}
            {teams.data
              ?.filter((team) => team.status === "active")
              .map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name}
                </option>
              ))}
          </SelectField>
        )}
        {conversation.automation_paused_at ? (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => actions.resumeAutomation.mutate()}
          >
            Let automations answer again
          </Button>
        ) : (
          <Button variant="secondary" disabled={busy} onClick={() => actions.takeOver.mutate()}>
            Take over from automations
          </Button>
        )}
      </div>
      <FormError error={error} />
    </div>
  );
}

/* ── Timeline ────────────────────────────────────────────────────────────── */

function Timeline({ items }: { items: TimelineItem[] }) {
  if (items.length === 0) return <p className="text-fg-muted text-sm">No messages yet.</p>;
  return (
    <ol aria-label="Timeline" className="max-h-[60vh] space-y-2 overflow-y-auto">
      {items.map((item) => {
        if (item.kind === "event") {
          return (
            <li key={`e-${item.event.id}`} className="text-fg-muted text-center text-xs">
              {describeEvent(item.event)} · {formatTime(item.at)}
            </li>
          );
        }
        if (item.kind === "note") {
          return (
            <li
              key={`n-${item.note.id}`}
              className="border-warning-line bg-warning-subtle rounded border px-3 py-2 text-sm"
            >
              <div className="text-warning-fg text-xs">
                Internal note · {item.note.author_name ?? "Someone"} · {formatTime(item.at)}
              </div>
              <p className="whitespace-pre-wrap">{item.note.body}</p>
            </li>
          );
        }
        const message = item.message;
        const outbound = message.direction === "outbound";
        const delivery = deliveryLabel(message);
        return (
          <li key={`m-${message.id}`} className={`flex ${outbound ? "justify-end" : ""}`}>
            <div
              className={`max-w-[80%] rounded px-3 py-2 text-sm ${
                outbound ? "bg-success-subtle" : "bg-muted"
              }`}
            >
              <p className="whitespace-pre-wrap">{messageText(message)}</p>
              <div className="text-fg-muted mt-1 text-right text-xs">
                {formatTime(item.at)}
                {delivery ? ` · ${delivery}` : ""}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/* ── Composer ────────────────────────────────────────────────────────────── */

function newKey() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;
}

function Composer({
  organizationId,
  conversation,
  actions,
}: {
  organizationId: string;
  conversation: Conversation;
  actions: Actions;
}) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [key, setKey] = useState(newKey);
  const fileInput = useRef<HTMLInputElement>(null);
  const sending = actions.send.isPending || actions.upload.isPending;

  const send = async (content: OutgoingContent) => {
    await actions.send.mutateAsync({ content, key });
    setKey(newKey());
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      if (file) {
        const media = await actions.upload.mutateAsync(file);
        await send({ type: "media", media_id: media.id, caption: text.trim() || undefined });
      } else if (text.trim()) {
        await send({ type: "text", text: text.trim() });
      } else {
        return;
      }
      setText("");
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
    } catch {
      // shown below from the mutation state
    }
  };

  if (!conversation.window_open) {
    return <TemplateComposer organizationId={organizationId} onSend={send} busy={sending} />;
  }

  return (
    <form onSubmit={onSubmit} className="border-line-subtle space-y-2 border-t pt-3">
      <label htmlFor="reply" className="block text-sm font-medium">
        Reply
      </label>
      <textarea
        id="reply"
        rows={3}
        maxLength={4096}
        value={text}
        onChange={(event) => setText(event.target.value)}
        className="border-line-strong w-full rounded border px-3 py-2"
        placeholder={file ? "Caption (optional)" : "Write a reply"}
      />
      <div className="flex flex-wrap items-center gap-3">
        <input
          ref={fileInput}
          type="file"
          aria-label="Attach a file"
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          className="text-sm"
        />
        <Button type="submit" busy={sending} className="ml-auto">
          Send
        </Button>
      </div>
      <p className="text-fg-muted text-xs">
        The 24-hour reply window closes {formatTime(conversation.window_expires_at)}.
      </p>
      <FormError error={actions.upload.error ?? actions.send.error} />
    </form>
  );
}

function TemplateComposer({
  organizationId,
  onSend,
  busy,
}: {
  organizationId: string;
  onSend: (content: OutgoingContent) => Promise<void>;
  busy: boolean;
}) {
  const templates = useReplyTemplates(organizationId);
  const [templateId, setTemplateId] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const template = templates.data?.find((item) => item.id === templateId);
  const parameters = template ? templateBodyParameters(template) : [];

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!template) return;
    setError(null);
    try {
      await onSend({
        type: "template",
        template_id: template.id,
        body_parameters: parameters.map((name) => values[name] ?? ""),
      });
      setTemplateId("");
      setValues({});
    } catch (caught) {
      setError(caught);
    }
  };

  return (
    <form onSubmit={onSubmit} className="border-line-subtle space-y-2 border-t pt-3">
      <p className="text-fg-secondary text-sm">
        The 24-hour window is closed. WhatsApp only allows an approved template until the customer
        writes again.
      </p>
      {templates.isError ? (
        <FormError error={templates.error} />
      ) : (
        <SelectField
          label="Template"
          value={templateId}
          onChange={(event) => {
            setTemplateId(event.target.value);
            setValues({});
          }}
        >
          <option value="">Choose a template</option>
          {templates.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name} ({item.language})
            </option>
          ))}
        </SelectField>
      )}
      {parameters.map((name) => (
        <div key={name}>
          <label htmlFor={`param-${name}`} className="block text-sm font-medium">
            {`Value for {{${name}}}`}
          </label>
          <input
            id={`param-${name}`}
            required
            maxLength={1024}
            value={values[name] ?? ""}
            onChange={(event) => setValues({ ...values, [name]: event.target.value })}
            className="border-line-strong mt-1 w-full rounded border px-3 py-2"
          />
        </div>
      ))}
      <Button type="submit" busy={busy} disabled={!template}>
        Send template
      </Button>
      <FormError error={error} />
    </form>
  );
}

/* ── Notes and contact ───────────────────────────────────────────────────── */

function NoteForm({ actions }: { actions: Actions }) {
  const [body, setBody] = useState("");
  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!body.trim()) return;
    actions.addNote.mutate(body.trim(), { onSuccess: () => setBody("") });
  };
  return (
    <form onSubmit={onSubmit} className="border-line-subtle space-y-2 border-t pt-3">
      <label htmlFor="note" className="block text-sm font-medium">
        Internal note (never sent to the customer)
      </label>
      <textarea
        id="note"
        rows={2}
        maxLength={10000}
        value={body}
        onChange={(event) => setBody(event.target.value)}
        className="border-warning-line bg-warning-subtle w-full rounded border px-3 py-2"
      />
      <Button type="submit" variant="secondary" busy={actions.addNote.isPending}>
        Add note
      </Button>
      <FormError error={actions.addNote.error} />
    </form>
  );
}

function ContactPanel({ conversation }: { conversation: Conversation }) {
  const { can } = useAuth();
  const customer = conversation.customer;
  return (
    <aside aria-label="Contact" className="border-line bg-surface space-y-2 rounded border p-4">
      <h3 className="font-semibold">Contact</h3>
      <p className="text-sm">{customer?.profile_name ?? "No WhatsApp name"}</p>
      <p className="text-fg-muted text-sm">{customer?.identifier_value ?? ""}</p>
      {can("contacts.read") && (
        <Link
          className="text-link text-sm hover:underline"
          href={`/contacts/view/?id=${conversation.contact_id}`}
        >
          Open contact
        </Link>
      )}
      <dl className="text-fg-muted pt-2 text-xs">
        <dt className="font-medium">Automations</dt>
        <dd>{conversation.automation_paused_at ? "Paused (a person is handling it)" : "On"}</dd>
        <dt className="mt-1 font-medium">Last customer message</dt>
        <dd>{formatTime(conversation.last_inbound_at) || "None"}</dd>
      </dl>
    </aside>
  );
}

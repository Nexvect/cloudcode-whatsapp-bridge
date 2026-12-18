"use client";

import {
  Check,
  CheckCheck,
  CircleAlert,
  Clock,
  Download,
  FileText,
  Image as ImageIcon,
  Mic,
  StickyNote,
  Video,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import { cn } from "@/components/ui/cn";
import { notifyError } from "@/components/ui/toaster";
import type { HistoryEvent, Media, Message, Note } from "@/features/inbox/api";
import {
  deliveryLabel,
  deliveryTick,
  describeEvent,
  formatClock,
  formatFileSize,
  messageText,
  type Tick,
} from "@/features/inbox/timeline";
import { apiFetch } from "@/lib/api/client";

/* ── Building blocks ──────────────────────────────────────────────────────────────────── */

export function DaySeparator({ label }: { label: string }) {
  return (
    <div className="flex justify-center py-3" role="separator" aria-label={label}>
      <span className="bg-surface text-fg-muted border-line-subtle rounded-full border px-3 py-0.5 text-xs font-medium shadow-xs">
        {label}
      </span>
    </div>
  );
}

const TICK_LABELS: Record<Tick, string> = {
  pending: "Sending",
  sent: "Sent",
  delivered: "Delivered",
  read: "Read",
  failed: "Not sent",
};

/** Clock while sending, one tick sent, two ticks delivered, blue ticks read, red alert failed. */
export function Ticks({ tick, label }: { tick: Tick; label?: string }) {
  const text = label ?? TICK_LABELS[tick];
  const icon = {
    pending: <Clock className="size-3.5" />,
    sent: <Check className="size-3.5" />,
    delivered: <CheckCheck className="size-3.5" />,
    read: <CheckCheck className="text-info-fg size-3.5" />,
    failed: <CircleAlert className="text-danger-fg size-3.5" />,
  }[tick];
  return (
    <span className="inline-flex items-center" title={text}>
      <span aria-hidden="true">{icon}</span>
      <span className="sr-only">{text}</span>
    </span>
  );
}

/** The bubble shape shared by real, pending and failed messages. */
export function BubbleFrame({
  outbound,
  groupStart,
  groupEnd,
  children,
  failed,
}: {
  outbound: boolean;
  groupStart: boolean;
  groupEnd: boolean;
  children: ReactNode;
  failed?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex px-4",
        outbound ? "justify-end" : "justify-start",
        groupEnd ? "pb-2" : "pb-0.5",
      )}
    >
      <div
        className={cn(
          "text-fg relative max-w-[min(34rem,85%)] rounded-2xl px-3 py-1.5 text-sm shadow-xs",
          outbound ? "bg-whatsapp-subtle" : "bg-surface border-line-subtle border",
          outbound && groupStart && "rounded-tr-md",
          !outbound && groupStart && "rounded-tl-md",
          failed && "ring-danger-line ring-1",
        )}
      >
        {children}
      </div>
    </div>
  );
}

function Meta({ children }: { children: ReactNode }) {
  return (
    <span className="text-fg-muted float-right mt-1 ml-3 inline-flex translate-y-0.5 items-center gap-1 text-[11px] tabular-nums">
      {children}
    </span>
  );
}

/* ── Messages ─────────────────────────────────────────────────────────────────────────── */

const MEDIA_ICONS = {
  image: ImageIcon,
  sticker: ImageIcon,
  video: Video,
  audio: Mic,
  document: FileText,
} as const;

/**
 * A file attached to a message. The API only gives a short-lived download link (it never shows
 * files in the browser), so this is a chip with a Download button rather than a preview.
 */
function MediaChip({ organizationId, media }: { organizationId: string; media: Media }) {
  const [busy, setBusy] = useState(false);
  const Icon = MEDIA_ICONS[media.kind] ?? FileText;
  const name = media.filename ?? `${media.kind[0]?.toUpperCase()}${media.kind.slice(1)}`;
  const available = media.state === "available";

  async function download() {
    setBusy(true);
    try {
      const link = await apiFetch<{ url: string }>(
        `/api/v1/organizations/${organizationId}/media/${media.id}/download-url`,
      );
      window.location.assign(link.url);
    } catch (error) {
      notifyError(error, { title: "Couldn't download the file", retry: () => void download() });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bg-canvas/60 border-line-subtle mb-1 flex items-center gap-2.5 rounded-lg border p-2">
      <span className="bg-muted text-fg-muted flex size-9 shrink-0 items-center justify-center rounded-md">
        <Icon aria-hidden="true" className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{name}</span>
        <span className="text-fg-muted block text-xs">
          {available ? formatFileSize(media.size_bytes) || media.kind : "Not available"}
        </span>
      </span>
      {available ? (
        <button
          type="button"
          onClick={download}
          disabled={busy}
          aria-label={`Download ${name}`}
          className="text-fg-muted hover:text-fg hover:bg-muted flex size-8 items-center justify-center rounded-md disabled:opacity-50"
        >
          <Download aria-hidden="true" className="size-4" />
        </button>
      ) : null}
    </div>
  );
}

export function MessageBubble({
  organizationId,
  message,
  groupStart,
  groupEnd,
}: {
  organizationId: string;
  message: Message;
  groupStart: boolean;
  groupEnd: boolean;
}) {
  const outbound = message.direction === "outbound";
  const tick = deliveryTick(message);
  const label = deliveryLabel(message);
  const text = message.media ? captionOf(message) : messageText(message);
  const failed = tick === "failed";
  return (
    <BubbleFrame outbound={outbound} groupStart={groupStart} groupEnd={groupEnd} failed={failed}>
      {message.media ? <MediaChip organizationId={organizationId} media={message.media} /> : null}
      {text ? <p className="break-words whitespace-pre-wrap">{text}</p> : null}
      <Meta>
        <time dateTime={message.occurred_at}>{formatClock(message.occurred_at)}</time>
        {tick ? <Ticks tick={tick} label={label ?? undefined} /> : null}
      </Meta>
      {failed && message.last_error_code ? (
        <p className="text-danger-fg clear-both pt-1 text-xs">
          Not delivered ({message.last_error_code})
        </p>
      ) : null}
    </BubbleFrame>
  );
}

function captionOf(message: Message): string {
  const caption = message.content.caption;
  return typeof caption === "string" ? caption : "";
}

/* ── Notes and history ────────────────────────────────────────────────────────────────── */

export function NoteBubble({
  note,
  pending,
  failed,
  actions,
}: {
  note: Pick<Note, "body" | "author_name" | "created_at">;
  pending?: boolean;
  failed?: boolean;
  actions?: ReactNode;
}) {
  return (
    <div className="flex justify-center px-4 pb-2">
      <div
        className={cn(
          "border-warning-line bg-warning-subtle w-full max-w-[min(40rem,92%)] rounded-xl border px-3 py-2 text-sm",
          failed && "ring-danger-line ring-1",
        )}
      >
        <div className="text-warning-fg mb-0.5 flex items-center gap-1.5 text-xs font-medium">
          <StickyNote aria-hidden="true" className="size-3.5" />
          <span>Internal note · {note.author_name ?? "You"}</span>
          <span className="text-fg-muted ml-auto inline-flex items-center gap-1 font-normal tabular-nums">
            {pending ? <Ticks tick="pending" label="Saving" /> : formatClock(note.created_at)}
          </span>
        </div>
        <p className="break-words whitespace-pre-wrap">{note.body}</p>
        {actions}
      </div>
    </div>
  );
}

export function EventLine({ event }: { event: HistoryEvent }) {
  return (
    <p className="text-fg-muted px-4 pb-2 text-center text-xs">
      {describeEvent(event)} · {formatClock(event.created_at)}
    </p>
  );
}

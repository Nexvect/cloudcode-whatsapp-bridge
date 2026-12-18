"use client";

import Link from "next/link";
import { useMemo } from "react";

import { useConnections, useTemplates, type Template } from "@/features/whatsapp/api";

const LINKS = [
  { href: "/bulk-messaging/", label: "Jobs" },
  { href: "/bulk-messaging/runs/", label: "Run history" },
] as const;

export function BulkNav({ current }: { current: string }) {
  return (
    <nav aria-label="Bulk messaging" className="border-line flex gap-4 border-b text-sm">
      {LINKS.map((link) => (
        <Link
          key={link.href}
          href={link.href}
          aria-current={link.href === current ? "page" : undefined}
          className={`-mb-px border-b-2 px-1 pb-2 ${
            link.href === current ? "border-fg font-medium" : "text-fg-muted border-transparent"
          }`}
        >
          {link.label}
        </Link>
      ))}
    </nav>
  );
}

export type Sender = {
  id: string;
  label: string;
  messagingAccountId: string;
  quality: string | null;
  paused: boolean;
};

/** The organization's numbers, with the account each belongs to (templates are per account). */
export function useSenders(organizationId: string): Sender[] {
  const connections = useConnections(organizationId);
  return useMemo(
    () =>
      (connections.data ?? []).flatMap((connection) =>
        connection.messaging_accounts.flatMap((account) =>
          (account.phone_numbers ?? []).map((number) => ({
            id: number.id,
            label: number.verified_name
              ? `${number.display_phone_number} (${number.verified_name})`
              : number.display_phone_number,
            messagingAccountId: number.messaging_account_id,
            quality: number.quality_rating ?? null,
            paused: number.sending_paused,
          })),
        ),
      ),
    [connections.data],
  );
}

/** Templates by id, for showing a job's template by name. */
export function useTemplateMap(organizationId: string): Map<string, Template> {
  const templates = useTemplates(organizationId);
  return useMemo(
    () => new Map((templates.data ?? []).map((template) => [template.id, template])),
    [templates.data],
  );
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={100}
      className="bg-muted h-2 w-full overflow-hidden rounded"
    >
      <div className="bg-accent h-full" style={{ width: `${value}%` }} />
    </div>
  );
}

export function formatTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "";
}

/**
 * A WhatsApp-style bubble showing the message as recipients will see it, updated as the job
 * is edited. Stand-ins in brackets are filled per contact when the job runs.
 */
export function MessagePreview({ text }: { text: string }) {
  return (
    <figure className="bg-subtle rounded-xl p-4">
      <figcaption className="text-fg-muted mb-2 text-xs font-medium">Preview</figcaption>
      <div className="bg-whatsapp-subtle text-fg ml-auto max-w-sm rounded-2xl rounded-tr-sm px-3 py-2 text-sm whitespace-pre-wrap shadow-xs">
        {text}
      </div>
    </figure>
  );
}

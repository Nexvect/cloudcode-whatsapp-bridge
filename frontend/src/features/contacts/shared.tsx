import Link from "next/link";
import type { ReactNode } from "react";

import type { ContactStatus, Tag } from "@/features/contacts/api";

export const STATUS_LABELS: Record<ContactStatus, string> = {
  active: "Active",
  archived: "Archived",
  merged: "Merged",
};

export function TagChip({ tag }: { tag: Tag }) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded bg-gray-100 px-2 py-0.5 text-xs"
      title={tag.name}
    >
      {tag.color ? (
        <span
          aria-hidden
          className="inline-block size-2 rounded-full"
          style={{ backgroundColor: tag.color }}
        />
      ) : null}
      {tag.name}
    </span>
  );
}

/** Links between the contact pages. */
export function ContactsNav({ current }: { current: string }) {
  const links: { href: string; label: string }[] = [
    { href: "/contacts/", label: "All contacts" },
    { href: "/contacts/duplicates/", label: "Duplicates" },
    { href: "/contacts/import/", label: "Import CSV" },
    { href: "/contacts/fields/", label: "Tags and fields" },
  ];
  return (
    <nav aria-label="Contacts" className="mb-4 flex gap-4 border-b border-gray-200 text-sm">
      {links.map((link) => (
        <Link
          key={link.href}
          href={link.href}
          aria-current={link.href === current ? "page" : undefined}
          className={`-mb-px border-b-2 px-1 pb-2 ${
            link.href === current
              ? "border-gray-900 font-medium"
              : "border-transparent text-gray-600 hover:text-gray-900"
          }`}
        >
          {link.label}
        </Link>
      ))}
    </nav>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <p className="rounded border border-dashed border-gray-300 p-6 text-center text-sm text-gray-500">
      {children}
    </p>
  );
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  return new Date(value).toLocaleString();
}

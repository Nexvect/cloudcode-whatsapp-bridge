"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Loading } from "@/components/ui/page";
import { ContactDetail } from "@/features/contacts/contact-detail";

/**
 * The dashboard is exported as static files, so a contact is chosen with `?id=` rather than a
 * dynamic route segment (which would need every id at build time).
 */
function ContactFromQuery() {
  const contactId = useSearchParams().get("id");
  // Remount when the id changes so the edit forms start from the new contact's values.
  return <ContactDetail key={contactId ?? ""} contactId={contactId} />;
}

export default function ContactPage() {
  return (
    <Suspense fallback={<Loading shape="detail" />}>
      <ContactFromQuery />
    </Suspense>
  );
}

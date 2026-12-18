"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";

import { routeTitle } from "@/components/app-shell/navigation";

/**
 * The signed-in pages are client components, so they cannot export `metadata`. This sets the
 * browser tab title from the route table instead, in the same "Page · CloudCode" form.
 */
export function RouteTitle() {
  const pathname = usePathname();
  useEffect(() => {
    const title = routeTitle(pathname);
    document.title = title ? `${title} · CloudCode` : "CloudCode WhatsApp Bridge";
  }, [pathname]);
  return null;
}

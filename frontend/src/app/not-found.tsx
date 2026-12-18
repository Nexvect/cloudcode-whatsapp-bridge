import Link from "next/link";

import { buttonClasses } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="bg-canvas flex min-h-screen flex-col items-center justify-center gap-3 px-6 text-center">
      <p className="text-fg-subtle text-sm font-medium">404</p>
      <h1 className="text-fg text-2xl font-semibold tracking-tight">This page does not exist</h1>
      <p className="text-fg-muted max-w-sm text-sm">
        The link may be old, or the page may have moved.
      </p>
      <Link href="/" className={buttonClasses({ variant: "primary", className: "mt-3" })}>
        Go to the dashboard
      </Link>
    </main>
  );
}

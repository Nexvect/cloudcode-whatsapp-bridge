import Link from "next/link";

import { buttonClasses } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-3 bg-canvas px-6 text-center">
      <p className="text-sm font-medium text-fg-subtle">404</p>
      <h1 className="text-2xl font-semibold tracking-tight text-fg">This page does not exist</h1>
      <p className="max-w-sm text-sm text-fg-muted">
        The link may be old, or the page may have moved.
      </p>
      <Link href="/" className={buttonClasses({ variant: "primary", className: "mt-3" })}>
        Go to the dashboard
      </Link>
    </main>
  );
}

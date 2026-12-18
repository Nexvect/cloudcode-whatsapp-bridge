import { MessageCircle } from "lucide-react";

import { ThemeToggle } from "@/components/app-shell/theme-toggle";
import { AuthShowcase } from "@/features/auth/auth-showcase";

/**
 * Sign-in, invitation and password pages: a picture of the product on the left (wide screens
 * only) and the form on the right.
 */
export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="bg-canvas min-h-screen lg:grid lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <AuthShowcase />
      <div className="relative flex min-h-screen flex-col overflow-hidden px-6 sm:px-10">
        {/* A faint green light in the top corner, so the form side isn't flat. */}
        <div
          aria-hidden="true"
          className="bg-whatsapp pointer-events-none absolute -top-40 -right-40 size-96 rounded-full opacity-[0.06] blur-3xl dark:opacity-[0.08]"
        />
        <header className="relative flex items-center justify-between py-4 lg:justify-end">
          <span className="text-fg flex items-center gap-2.5 lg:hidden">
            <span className="bg-accent text-on-accent flex size-8 items-center justify-center rounded-lg shadow-xs">
              <MessageCircle aria-hidden="true" className="size-4" />
            </span>
            <span className="text-lg font-semibold tracking-tight">CloudCode</span>
          </span>
          <ThemeToggle />
        </header>
        <main className="relative mx-auto flex w-full max-w-[25rem] flex-1 flex-col justify-center space-y-7 py-10">
          {children}
        </main>
        <footer className="text-fg-subtle relative mx-auto flex w-full max-w-[25rem] flex-col gap-1 py-6 text-center text-xs sm:flex-row sm:justify-between sm:text-left">
          <span>Invite only. Ask your admin if you need an account.</span>
          <span>© {new Date().getFullYear()} CloudCode</span>
        </footer>
      </div>
    </div>
  );
}

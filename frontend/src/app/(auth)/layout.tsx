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
      <div className="flex min-h-screen flex-col px-6 sm:px-10">
        <header className="flex items-center justify-between py-4 lg:justify-end">
          <span className="text-fg flex items-center gap-2.5 lg:hidden">
            <span className="bg-accent text-on-accent flex size-8 items-center justify-center rounded-lg">
              <MessageCircle aria-hidden="true" className="size-4" />
            </span>
            <span className="text-lg font-semibold tracking-tight">CloudCode</span>
          </span>
          <ThemeToggle />
        </header>
        <main className="mx-auto flex w-full max-w-[25rem] flex-1 flex-col justify-center space-y-7 py-10">
          {children}
        </main>
        <footer className="text-fg-subtle mx-auto flex w-full max-w-[25rem] flex-col gap-1 py-6 text-center text-xs sm:flex-row sm:justify-between sm:text-left">
          <span>Invite only. Ask your admin if you need an account.</span>
          <span>© {new Date().getFullYear()} CloudCode</span>
        </footer>
      </div>
    </div>
  );
}

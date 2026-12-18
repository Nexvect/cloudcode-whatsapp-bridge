import { MessageCircle } from "lucide-react";

import { ThemeToggle } from "@/components/app-shell/theme-toggle";

export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="relative flex min-h-screen flex-col items-center bg-subtle px-4">
      <div className="absolute top-3 right-3 sm:top-4 sm:right-4">
        <ThemeToggle />
      </div>
      <div className="mt-[12vh] mb-6 flex items-center gap-2.5 text-fg">
        <span className="flex size-8 items-center justify-center rounded-lg bg-accent text-on-accent shadow-xs">
          <MessageCircle aria-hidden="true" className="size-4" />
        </span>
        <span className="text-lg font-semibold tracking-tight">CloudCode</span>
      </div>
      <main className="w-full max-w-sm space-y-6 rounded-xl border border-line bg-surface p-6 shadow-sm sm:p-8">
        {children}
      </main>
    </div>
  );
}

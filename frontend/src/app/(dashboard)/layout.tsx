import { AuthGuard } from "@/components/app-shell/auth-guard";
import { CommandPalette } from "@/components/app-shell/command-palette";
import { RouteTitle } from "@/components/app-shell/route-title";
import { ShellProvider } from "@/components/app-shell/shell-context";
import { Sidebar } from "@/components/app-shell/sidebar";
import { TopBar } from "@/components/app-shell/top-bar";
import { LiveProvider } from "@/features/inbox/live-provider";

export default function DashboardLayout({ children }: LayoutProps<"/">) {
  return (
    <AuthGuard>
      <ShellProvider>
        <LiveProvider>
          <a
            href="#main"
            className="bg-surface-raised text-fg sr-only z-50 rounded-md px-3 py-2 text-sm font-medium shadow-md focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
          >
            Skip to content
          </a>
          <RouteTitle />
          <div className="bg-canvas flex min-h-screen">
            <Sidebar />
            <div className="flex min-w-0 flex-1 flex-col">
              <TopBar />
              <main
                id="main"
                tabIndex={-1}
                className="flex-1 px-4 py-6 outline-none sm:px-8 sm:py-8"
              >
                {children}
              </main>
            </div>
          </div>
          <CommandPalette />
        </LiveProvider>
      </ShellProvider>
    </AuthGuard>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { SETTINGS_SECTIONS } from "@/components/app-shell/navigation";
import { cn } from "@/components/ui/cn";
import { useAuth } from "@/lib/auth/auth-provider";

export default function SettingsLayout({ children }: LayoutProps<"/settings">) {
  const pathname = usePathname();
  const { can } = useAuth();
  const sections = SETTINGS_SECTIONS.filter((s) => !s.permission || can(s.permission));

  return (
    <div className="flex flex-col gap-6 md:flex-row md:gap-10">
      <nav aria-label="Settings" className="shrink-0 md:w-48">
        <ul className="-mx-1 flex gap-1 overflow-x-auto px-1 pb-1 md:mx-0 md:flex-col md:overflow-visible md:px-0 md:pb-0">
          {sections.map((section) => {
            const active = pathname.startsWith(section.href.replace(/\/$/, ""));
            return (
              <li key={section.href} className="shrink-0">
                <Link
                  href={section.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "text-ui block rounded-md px-2.5 py-1.5 whitespace-nowrap transition-colors",
                    active
                      ? "bg-muted text-fg font-medium"
                      : "text-fg-muted hover:bg-subtle hover:text-fg",
                  )}
                >
                  {section.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { SETTINGS_SECTIONS } from "@/components/app-shell/navigation";
import { useAuth } from "@/lib/auth/auth-provider";

export default function SettingsLayout({ children }: LayoutProps<"/settings">) {
  const pathname = usePathname();
  const { can } = useAuth();
  const sections = SETTINGS_SECTIONS.filter((s) => !s.permission || can(s.permission));

  return (
    <div className="flex gap-8">
      <nav aria-label="Settings" className="w-44 shrink-0">
        <ul className="space-y-1">
          {sections.map((section) => {
            const active = pathname.startsWith(section.href.replace(/\/$/, ""));
            return (
              <li key={section.href}>
                <Link
                  href={section.href}
                  aria-current={active ? "page" : undefined}
                  className={`block rounded px-2 py-1.5 text-sm ${
                    active ? "bg-gray-100 font-medium" : "text-gray-700 hover:bg-gray-50"
                  }`}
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

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_ITEMS } from "@/components/app-shell/navigation";

export function Sidebar() {
  const pathname = usePathname();

  return (
    <nav aria-label="Main" className="w-60 shrink-0 border-r border-gray-200 p-4">
      <p className="mb-6 px-2 text-lg font-bold">CloudCode</p>
      <ul className="space-y-1">
        {NAV_ITEMS.map((item) => {
          const active = pathname === item.href || pathname === item.href.replace(/\/$/, "");
          if (!item.ready) {
            return (
              <li key={item.href}>
                <span
                  aria-disabled="true"
                  className="block cursor-not-allowed rounded px-2 py-1.5 text-sm text-gray-400"
                  title="Coming in a later work package"
                >
                  {item.label}
                </span>
              </li>
            );
          }
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`block rounded px-2 py-1.5 text-sm ${
                  active ? "bg-gray-900 text-white" : "text-gray-700 hover:bg-gray-100"
                }`}
              >
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

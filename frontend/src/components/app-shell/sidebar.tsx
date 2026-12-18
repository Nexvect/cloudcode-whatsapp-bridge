"use client";

import { MessageCircle, PanelLeftClose } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import {
  isActive,
  NAV_GROUP_LABELS,
  visibleNavItems,
  type NavGroup,
  type NavItem,
} from "@/components/app-shell/navigation";
import { useShell } from "@/components/app-shell/shell-context";
import { cn } from "@/components/ui/cn";
import { Sheet } from "@/components/ui/dialog";
import { Kbd } from "@/components/ui/kbd";
import { Tooltip } from "@/components/ui/tooltip";
import { useAuth } from "@/lib/auth/auth-provider";

export { isActive };

const GROUP_ORDER: NavGroup[] = ["workspace", "organization", "platform"];

/**
 * Labels stay in the page while the sidebar collapses: they fade and shrink to nothing while the
 * rail narrows, so the icons never jump. Screen readers still read each label as the link's
 * name. Reduced motion makes the change instant (see globals.css).
 */
const labelMotion =
  "overflow-hidden whitespace-nowrap transition-[opacity,max-width,margin] duration-200 ease-[var(--ease-enter)]";

function labelState(compact: boolean, width = "max-w-44") {
  return compact ? "ml-0 max-w-0 opacity-0" : `ml-2.5 ${width} opacity-100`;
}

function BrandMark({ compact }: { compact: boolean }) {
  return (
    <Link
      href="/"
      className="text-fg flex h-14 shrink-0 items-center px-3.5"
      aria-label="CloudCode, go to the dashboard"
    >
      <span className="bg-accent text-on-accent flex size-7 shrink-0 items-center justify-center rounded-lg shadow-xs">
        <MessageCircle aria-hidden="true" className="size-4" />
      </span>
      <span
        aria-hidden="true"
        className={cn("text-[15px] font-semibold tracking-tight", labelMotion, labelState(compact))}
      >
        CloudCode
      </span>
    </Link>
  );
}

function NavLink({
  item,
  active,
  compact,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  compact: boolean;
  onNavigate?: () => void;
}) {
  const Icon = item.icon;
  return (
    <Tooltip content={item.label} side="right" disabled={!compact}>
      <Link
        href={item.href}
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        className={cn(
          "group text-ui flex h-8 items-center rounded-md px-2.5 font-medium transition-colors",
          active
            ? "bg-surface text-fg ring-line shadow-xs ring-1"
            : "text-fg-muted hover:bg-muted hover:text-fg",
        )}
      >
        <Icon
          aria-hidden="true"
          className={cn(
            "size-4 shrink-0",
            active ? "text-fg" : "text-fg-subtle group-hover:text-fg-muted",
          )}
        />
        <span className={cn("truncate", labelMotion, labelState(compact))}>{item.label}</span>
      </Link>
    </Tooltip>
  );
}

/** The grouped list of links, shared by the desktop sidebar and the mobile drawer. */
export function NavList({ compact, onNavigate }: { compact: boolean; onNavigate?: () => void }) {
  const pathname = usePathname();
  const { me, membership } = useAuth();
  const items = visibleNavItems(me, membership).filter((item) => item.ready);

  return (
    <div className="flex flex-col gap-5">
      {GROUP_ORDER.map((group) => {
        const groupItems = items.filter((item) => item.group === group);
        if (groupItems.length === 0) return null;
        return (
          <div key={group} role="group" aria-label={NAV_GROUP_LABELS[group]}>
            <div aria-hidden="true" className="relative mb-1 h-4">
              <p
                className={cn(
                  "text-fg-subtle absolute inset-0 px-2.5 text-[11px] leading-4 font-semibold tracking-wide whitespace-nowrap uppercase",
                  "transition-opacity duration-200",
                  compact ? "opacity-0" : "opacity-100",
                )}
              >
                {NAV_GROUP_LABELS[group]}
              </p>
              <span
                className={cn(
                  "bg-line absolute top-1/2 left-4.5 h-px w-6 -translate-x-1/2 transition-opacity duration-200",
                  compact ? "opacity-100" : "opacity-0",
                )}
              />
            </div>
            <ul className="flex flex-col gap-0.5">
              {groupItems.map((item) => (
                <li key={item.href}>
                  <NavLink
                    item={item}
                    active={isActive(pathname, item.href)}
                    compact={compact}
                    onNavigate={onNavigate}
                  />
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

/** "⌘B" on Apple devices, "Ctrl+B" elsewhere. */
function useToggleShortcutLabel(): string {
  const [isApple] = useState(
    () => typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform),
  );
  return isApple ? "⌘B" : "Ctrl+B";
}

/**
 * Desktop: a fixed column that collapses to an icon rail with a smooth slide (remembered between
 * visits and across tabs, toggled with ⌘B / Ctrl+B). Collapsed links show their label in a
 * tooltip. Below 1024px it is hidden, and the same links open in a drawer from the top bar.
 */
export function Sidebar() {
  const { collapsed, toggleCollapsed, navOpen, setNavOpen } = useShell();
  const shortcut = useToggleShortcutLabel();
  const toggleLabel = collapsed ? "Expand sidebar" : "Collapse sidebar";

  return (
    <>
      <nav
        aria-label="Main"
        data-collapsed={collapsed ? "" : undefined}
        className={cn(
          "border-line bg-sidebar sticky top-0 hidden h-screen shrink-0 flex-col overflow-hidden border-r lg:flex",
          "transition-[width] duration-250 ease-[var(--ease-enter)]",
          collapsed ? "w-14" : "w-60",
        )}
      >
        <BrandMark compact={collapsed} />
        <div className="flex-1 overflow-x-hidden overflow-y-auto px-2.5 py-3">
          <NavList compact={collapsed} />
        </div>
        <div className="border-line-subtle border-t px-2.5 py-2">
          <Tooltip
            content={
              <span className="flex items-center gap-2">
                {toggleLabel}
                <Kbd className="border-on-inverse/20 bg-transparent text-current">{shortcut}</Kbd>
              </span>
            }
            side="right"
          >
            <button
              type="button"
              onClick={toggleCollapsed}
              aria-label={toggleLabel}
              aria-expanded={!collapsed}
              aria-keyshortcuts="Meta+B Control+B"
              className="text-ui text-fg-muted hover:bg-muted hover:text-fg flex h-8 w-full items-center rounded-md px-2.5 font-medium transition-colors"
            >
              <PanelLeftClose
                aria-hidden="true"
                className={cn(
                  "size-4 shrink-0 transition-transform duration-250 ease-[var(--ease-enter)]",
                  collapsed && "rotate-180",
                )}
              />
              <span aria-hidden="true" className={cn(labelMotion, labelState(collapsed))}>
                Collapse
              </span>
            </button>
          </Tooltip>
        </div>
      </nav>

      <Sheet open={navOpen} onOpenChange={setNavOpen} title="Navigation">
        <nav aria-label="Main" className="flex h-full flex-col">
          <BrandMark compact={false} />
          <div className="flex-1 overflow-y-auto px-3 py-3">
            <NavList compact={false} onNavigate={() => setNavOpen(false)} />
          </div>
        </nav>
      </Sheet>
    </>
  );
}

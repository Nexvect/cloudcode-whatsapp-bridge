"use client";

import { MessageCircle, PanelLeft, PanelLeftClose } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import {
  isActive,
  NAV_GROUP_LABELS,
  visibleNavItems,
  type NavGroup,
  type NavItem,
} from "@/components/app-shell/navigation";
import { useShell } from "@/components/app-shell/shell-context";
import { buttonClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Sheet } from "@/components/ui/dialog";
import { Tooltip } from "@/components/ui/tooltip";
import { useAuth } from "@/lib/auth/auth-provider";

export { isActive };

const GROUP_ORDER: NavGroup[] = ["workspace", "organization", "platform"];

function BrandMark({ compact }: { compact: boolean }) {
  return (
    <Link
      href="/"
      className={cn(
        "text-fg flex h-14 shrink-0 items-center gap-2.5",
        compact ? "justify-center" : "px-4",
      )}
      aria-label="CloudCode, go to the dashboard"
    >
      <span className="bg-accent text-on-accent flex size-7 shrink-0 items-center justify-center rounded-lg shadow-xs">
        <MessageCircle aria-hidden="true" className="size-4" />
      </span>
      {compact ? null : <span className="text-[15px] font-semibold tracking-tight">CloudCode</span>}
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
  const link = (
    <Link
      href={item.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      aria-label={compact ? item.label : undefined}
      className={cn(
        "group text-ui flex h-8 items-center gap-2.5 rounded-md px-2.5 font-medium transition-colors",
        compact && "justify-center px-0",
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
      {compact ? null : <span className="truncate">{item.label}</span>}
    </Link>
  );
  return compact ? (
    <Tooltip content={item.label} side="right">
      {link}
    </Tooltip>
  ) : (
    link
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
            {compact ? (
              <div className="bg-line mx-auto mb-2 h-px w-6" aria-hidden="true" />
            ) : (
              <p
                aria-hidden="true"
                className="text-fg-subtle mb-1 px-2.5 text-[11px] font-semibold tracking-wide uppercase"
              >
                {NAV_GROUP_LABELS[group]}
              </p>
            )}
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

/**
 * Desktop: a fixed column that collapses to an icon rail (remembered between visits).
 * Below 1024px it is hidden, and the same links open in a drawer from the top bar's menu button.
 */
export function Sidebar() {
  const { collapsed, toggleCollapsed, navOpen, setNavOpen } = useShell();
  const toggleLabel = collapsed ? "Expand sidebar" : "Collapse sidebar";

  return (
    <>
      <nav
        aria-label="Main"
        className={cn(
          "border-line bg-sidebar sticky top-0 hidden h-screen shrink-0 flex-col border-r lg:flex",
          "transition-[width] duration-200 ease-[var(--ease-enter)]",
          collapsed ? "w-14" : "w-60",
        )}
      >
        <BrandMark compact={collapsed} />
        <div
          className={cn(
            "flex-1 overflow-x-hidden overflow-y-auto py-3",
            collapsed ? "px-2" : "px-3",
          )}
        >
          <NavList compact={collapsed} />
        </div>
        <div
          className={cn(
            "border-line-subtle flex border-t py-2",
            collapsed ? "justify-center" : "px-3",
          )}
        >
          <Tooltip content={toggleLabel} side="right">
            <button
              type="button"
              onClick={toggleCollapsed}
              aria-label={toggleLabel}
              aria-expanded={!collapsed}
              className={buttonClasses({ variant: "ghost", size: "icon-sm" })}
            >
              {collapsed ? <PanelLeft aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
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

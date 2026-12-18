"use client";

import {
  Building2,
  ChevronsUpDown,
  LogOut,
  Menu as MenuIcon,
  Monitor,
  Moon,
  Search,
  ShieldCheck,
  Sun,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { routeTitle } from "@/components/app-shell/navigation";
import { useShell } from "@/components/app-shell/shell-context";
import { ThemeToggle } from "@/components/app-shell/theme-toggle";
import { Avatar } from "@/components/ui/avatar";
import { buttonClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Kbd } from "@/components/ui/kbd";
import {
  Menu,
  MenuGroup,
  MenuItem,
  MenuLinkItem,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
} from "@/components/ui/menu";
import { NotificationBell } from "@/features/notifications/notifications";
import { useAuth } from "@/lib/auth/auth-provider";
import { ROLE_LABELS } from "@/lib/auth/permissions";
import { isThemePreference } from "@/lib/theme/theme";
import { useTheme } from "@/lib/theme/use-theme";

/** "⌘K" on Apple devices, "Ctrl K" elsewhere. */
function useShortcutLabel(): string {
  const [isApple] = useState(
    () => typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform),
  );
  return isApple ? "⌘K" : "Ctrl K";
}

function OrganizationSwitcher() {
  const router = useRouter();
  const { me, membership, switchOrganization } = useAuth();
  if (!me || !membership) return null;
  const memberships = me.memberships;

  // The switcher appears only when there is a real choice to make.
  if (memberships.length < 2) {
    return (
      <span className="text-ui text-fg hidden truncate font-medium sm:block">
        {membership.organization_name}
      </span>
    );
  }
  return (
    <Menu
      align="start"
      trigger={
        <button
          type="button"
          aria-label={`Organization: ${membership.organization_name}. Switch organization`}
          className={buttonClasses({ variant: "ghost", size: "sm", className: "max-w-56 gap-1.5" })}
        >
          <Building2 aria-hidden="true" />
          <span className="truncate">{membership.organization_name}</span>
          <ChevronsUpDown aria-hidden="true" className="text-fg-subtle" />
        </button>
      }
    >
      <MenuRadioGroup
        value={membership.organization_id}
        onValueChange={(id) => {
          if (id === membership.organization_id) return;
          switchOrganization(id);
          router.push("/");
        }}
      >
        <MenuGroup label="Organizations">
          {memberships.map((m) => (
            <MenuRadioItem key={m.organization_id} value={m.organization_id}>
              <span className="truncate">{m.organization_name}</span>
            </MenuRadioItem>
          ))}
        </MenuGroup>
      </MenuRadioGroup>
    </Menu>
  );
}

function UserMenu() {
  const router = useRouter();
  const { me, membership, signOut } = useAuth();
  const { preference, setPreference } = useTheme();
  const [signingOut, setSigningOut] = useState(false);
  if (!me) return null;
  const name = me.user.full_name;
  const role = membership ? ROLE_LABELS[membership.role] : null;

  return (
    <Menu
      trigger={
        <button
          type="button"
          aria-label={`Account menu for ${name}`}
          className="hover:bg-muted flex items-center gap-2 rounded-full p-0.5 outline-offset-2"
        >
          <Avatar name={name} size="md" />
        </button>
      }
      className="min-w-60"
    >
      <div className="px-2 pt-1.5 pb-2">
        <p className="text-fg truncate text-sm font-medium">{name}</p>
        <p className="text-fg-muted truncate text-xs">
          {me.user.email}
          {role ? ` · ${role}` : ""}
        </p>
      </div>
      <MenuSeparator />
      <MenuLinkItem render={<Link href="/settings/security/" />}>
        <ShieldCheck aria-hidden="true" />
        My security
      </MenuLinkItem>
      <MenuSeparator />
      <MenuRadioGroup
        value={preference}
        onValueChange={(value) => {
          if (isThemePreference(value)) setPreference(value);
        }}
      >
        <MenuGroup label="Theme">
          <MenuRadioItem value="light">
            <Sun aria-hidden="true" />
            Light
          </MenuRadioItem>
          <MenuRadioItem value="dark">
            <Moon aria-hidden="true" />
            Dark
          </MenuRadioItem>
          <MenuRadioItem value="system">
            <Monitor aria-hidden="true" />
            Match system
          </MenuRadioItem>
        </MenuGroup>
      </MenuRadioGroup>
      <MenuSeparator />
      <MenuItem
        disabled={signingOut}
        onClick={() => {
          setSigningOut(true);
          void signOut().finally(() => router.replace("/login/"));
        }}
      >
        <LogOut aria-hidden="true" />
        Sign out
      </MenuItem>
    </Menu>
  );
}

/**
 * The bar across the top of every signed-in page. Left: the drawer button (small screens), the
 * organization and the page title. Right: search, notifications, the account menu and, in the
 * very corner, the light/dark switch.
 */
export function TopBar() {
  const { me } = useAuth();
  const { setNavOpen, setPaletteOpen } = useShell();
  const pathname = usePathname();
  const shortcut = useShortcutLabel();
  if (!me) return null;
  const title = routeTitle(pathname);

  return (
    <header className="border-line bg-canvas/85 sticky top-0 z-30 flex h-14 shrink-0 items-center gap-2 border-b px-3 backdrop-blur-md sm:px-5">
      <button
        type="button"
        aria-label="Open navigation"
        onClick={() => setNavOpen(true)}
        className={buttonClasses({ variant: "ghost", size: "icon", className: "lg:hidden" })}
      >
        <MenuIcon aria-hidden="true" />
      </button>

      <div className="flex min-w-0 items-center gap-1.5">
        <OrganizationSwitcher />
        {title ? (
          <>
            <span aria-hidden="true" className="text-fg-subtle hidden md:block">
              /
            </span>
            <span className="text-ui text-fg-muted hidden truncate md:block">{title}</span>
          </>
        ) : null}
      </div>

      <div className="ml-auto flex items-center gap-1">
        <button
          type="button"
          onClick={() => setPaletteOpen(true)}
          aria-label="Search and jump to"
          aria-keyshortcuts="Meta+K Control+K"
          className={cn(
            "border-line bg-surface text-ui text-fg-subtle hidden h-8 w-56 items-center gap-2 rounded-md border px-2.5 shadow-xs transition-colors sm:flex",
            "hover:border-line-strong hover:text-fg-muted",
          )}
        >
          <Search aria-hidden="true" className="size-4" />
          <span className="flex-1 text-left">Search…</span>
          <Kbd>{shortcut}</Kbd>
        </button>
        <button
          type="button"
          onClick={() => setPaletteOpen(true)}
          aria-label="Search and jump to"
          className={buttonClasses({ variant: "ghost", size: "icon", className: "sm:hidden" })}
        >
          <Search aria-hidden="true" />
        </button>
        <NotificationBell />
        <UserMenu />
        <span aria-hidden="true" className="bg-line mx-1 h-5 w-px" />
        <ThemeToggle />
      </div>
    </header>
  );
}

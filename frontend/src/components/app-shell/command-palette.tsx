"use client";

import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import {
  Building2,
  CornerDownLeft,
  Monitor,
  Moon,
  Search,
  Sun,
  type LucideIcon,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { NAV_GROUP_LABELS, visibleNavItems } from "@/components/app-shell/navigation";
import { usePageCommandList } from "@/components/app-shell/page-commands";
import { useShell } from "@/components/app-shell/shell-context";
import { cn } from "@/components/ui/cn";
import { Kbd } from "@/components/ui/kbd";
import { backdrop } from "@/components/ui/overlay-classes";
import { useAuth } from "@/lib/auth/auth-provider";
import { useTheme } from "@/lib/theme/use-theme";

export type Command = {
  id: string;
  label: string;
  section: string;
  icon: LucideIcon;
  keywords?: string;
  run: () => void;
};

/**
 * Rank commands for a query: every word must appear in the label or keywords. Labels that start
 * with the query come first, then other label matches, then keyword-only matches.
 */
export function filterCommands(commands: readonly Command[], query: string): Command[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...commands];
  const scored: { command: Command; score: number }[] = [];
  for (const command of commands) {
    const label = command.label.toLowerCase();
    const haystack = `${label} ${command.keywords?.toLowerCase() ?? ""} ${command.section.toLowerCase()}`;
    if (!words.every((word) => haystack.includes(word))) continue;
    const joined = words.join(" ");
    const score = label.startsWith(joined) ? 0 : label.includes(joined) ? 1 : 2;
    scored.push({ command, score });
  }
  return scored.sort((a, b) => a.score - b.score).map((entry) => entry.command);
}

/** Open the palette with ⌘K / Ctrl+K from anywhere in the signed-in app. */
function useOpenShortcut(open: () => void) {
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        open();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);
}

/**
 * ⌘K: run the current page's commands, jump to any page you can open, switch organization or
 * change the theme. A combobox input drives a listbox; arrow keys move, Enter runs, Escape
 * closes.
 */
export function CommandPalette() {
  const router = useRouter();
  const { paletteOpen, setPaletteOpen } = useShell();
  const { me, membership, switchOrganization } = useAuth();
  const { setPreference } = useTheme();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();

  const pageCommands = usePageCommandList();

  useOpenShortcut(() => setPaletteOpen(true));

  const commands = useMemo<Command[]>(() => {
    // The page's own commands (e.g. inbox actions) come first: they are about what is on screen.
    const list: Command[] = [...pageCommands];
    for (const item of visibleNavItems(me, membership)) {
      if (!item.ready) continue;
      list.push({
        id: `nav:${item.href}`,
        label: item.label,
        section: NAV_GROUP_LABELS[item.group],
        icon: item.icon,
        keywords: item.keywords,
        run: () => router.push(item.href),
      });
    }
    if (me && me.memberships.length > 1) {
      for (const m of me.memberships) {
        if (m.organization_id === membership?.organization_id) continue;
        list.push({
          id: `org:${m.organization_id}`,
          label: `Switch to ${m.organization_name}`,
          section: "Organization",
          icon: Building2,
          keywords: "organization switch",
          run: () => {
            switchOrganization(m.organization_id);
            router.push("/");
          },
        });
      }
    }
    list.push(
      {
        id: "theme:light",
        label: "Light theme",
        section: "Theme",
        icon: Sun,
        keywords: "appearance mode",
        run: () => setPreference("light"),
      },
      {
        id: "theme:dark",
        label: "Dark theme",
        section: "Theme",
        icon: Moon,
        keywords: "appearance mode night",
        run: () => setPreference("dark"),
      },
      {
        id: "theme:system",
        label: "Match system theme",
        section: "Theme",
        icon: Monitor,
        keywords: "appearance mode auto",
        run: () => setPreference("system"),
      },
    );
    return list;
  }, [pageCommands, me, membership, router, switchOrganization, setPreference]);

  const results = filterCommands(commands, query);
  const active = results[Math.min(activeIndex, results.length - 1)];

  function close() {
    setPaletteOpen(false);
  }

  function runCommand(command: Command) {
    close();
    // Let the dialog start closing before a theme sweep or navigation begins.
    window.setTimeout(command.run, 0);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (results.length === 0) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((i) => (i + 1) % results.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((i) => (i - 1 + results.length) % results.length);
    } else if (event.key === "Home") {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setActiveIndex(results.length - 1);
    } else if (event.key === "Enter" && active) {
      event.preventDefault();
      runCommand(active);
    }
  }

  // Keep the highlighted row in view as the arrow keys move it.
  useEffect(() => {
    if (!active) return;
    document.getElementById(`${listId}-${active.id}`)?.scrollIntoView({ block: "nearest" });
  }, [active, listId]);

  let lastSection = "";

  return (
    <BaseDialog.Root
      open={paletteOpen}
      onOpenChange={(open) => {
        setPaletteOpen(open);
        if (open) {
          setQuery("");
          setActiveIndex(0);
        }
      }}
    >
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className={backdrop} />
        <BaseDialog.Popup
          initialFocus={inputRef}
          className={cn(
            "fixed top-[12vh] left-1/2 z-50 flex max-h-[min(28rem,70vh)] w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 flex-col overflow-hidden",
            "border-line bg-surface-raised text-fg rounded-xl border shadow-lg outline-none",
            "transition-[opacity,transform] duration-150 ease-[var(--ease-enter)]",
            "data-[ending-style]:opacity-0 data-[starting-style]:scale-[0.97] data-[starting-style]:opacity-0",
          )}
        >
          <BaseDialog.Title className="sr-only">Search and jump to</BaseDialog.Title>
          <div className="border-line-subtle flex items-center gap-2.5 border-b px-4">
            <Search aria-hidden="true" className="text-fg-subtle size-4 shrink-0" />
            <input
              ref={inputRef}
              type="text"
              role="combobox"
              aria-expanded="true"
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={active ? `${listId}-${active.id}` : undefined}
              aria-label="Search pages and commands"
              placeholder="Search pages and commands…"
              autoComplete="off"
              spellCheck={false}
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActiveIndex(0);
              }}
              onKeyDown={onKeyDown}
              className="text-fg placeholder:text-fg-subtle h-12 flex-1 bg-transparent text-sm outline-none"
            />
            <Kbd>Esc</Kbd>
          </div>
          <ul
            id={listId}
            role="listbox"
            aria-label="Results"
            className="flex-1 overflow-y-auto p-1.5"
          >
            {results.length === 0 ? (
              <li role="presentation" className="text-fg-muted px-3 py-8 text-center text-sm">
                Nothing matches “{query.trim()}”.
              </li>
            ) : (
              results.map((command) => {
                const showSection = !query.trim() && command.section !== lastSection;
                lastSection = command.section;
                const Icon = command.icon;
                const selected = command.id === active?.id;
                return (
                  <li key={command.id} role="presentation">
                    {showSection ? (
                      <p
                        aria-hidden="true"
                        className="text-fg-subtle px-2.5 pt-2.5 pb-1 text-[11px] font-semibold tracking-wide uppercase"
                      >
                        {command.section}
                      </p>
                    ) : null}
                    <div
                      id={`${listId}-${command.id}`}
                      role="option"
                      aria-selected={selected}
                      onMouseMove={() => setActiveIndex(results.indexOf(command))}
                      onClick={() => runCommand(command)}
                      className={cn(
                        "text-ui flex h-9 cursor-default items-center gap-2.5 rounded-md px-2.5",
                        selected ? "bg-muted text-fg" : "text-fg-secondary",
                      )}
                    >
                      <Icon aria-hidden="true" className="text-fg-muted size-4 shrink-0" />
                      <span className="flex-1 truncate">{command.label}</span>
                      {selected ? (
                        <CornerDownLeft aria-hidden="true" className="text-fg-subtle size-3.5" />
                      ) : null}
                    </div>
                  </li>
                );
              })
            )}
          </ul>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}

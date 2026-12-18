# UI/UX revamp roadmap: 3 phases

Status: Phases 1 and 2 built and merged; Phase 3 built as a draft (see "What Phase 3 delivered", including what is left). Built on the audit and research in [research.md](research.md).
Next: loading, error feedback and forms are planned in [feedback-roadmap.md](feedback-roadmap.md).
Each phase ends with working, tested, deployable software, like the delivery roadmap in
[../roadmap.md](../roadmap.md). The backend does not change, except where a phase says
"needs an API" (listed in each phase's risks).

```
 Phase 1: Foundations          Phase 2: Inbox                 Phase 3: Every other screen
 design system + app shell ──▶ the core daily workflow   ──▶  + polish and quality gates
 (tokens, components, shell,   (3-pane layout, fast chat,     (contacts, bulk, automations,
  optimistic + toast helpers)   optimistic actions, keys)      reports, settings, auth, ops)
```

Why this order: Phase 1 is what makes every later screen faster to build and consistent. The
inbox is where agents spend their whole day, so it gets the biggest share of attention second.
Phase 3 applies the same kit to the remaining, simpler screens.

## Design principles (apply to every phase)

1. **Calm by default.** Neutral greys, one accent, status colours only for meaning. Content
   first, chrome quiet.
2. **Instant feedback.** Anything common and reversible updates the screen before the server
   answers (under 0.1 s). Anything risky shows an honest pending state.
3. **Undo over confirm.** Confirm only what cannot be undone, and say exactly what will happen.
4. **Keyboard first, mouse friendly.** Every action reachable by keyboard; ⌘K finds anything.
5. **Restrained motion.** 100–250 ms fades and small slides, `transform`/`opacity` only,
   reduced-motion respected. No page transitions, bounces or decorative animation.
6. **Accessible to WCAG 2.2 AA.** Focus never hidden, 24 px minimum targets, no drag-only
   actions.
7. **Plain English stays.** The current copy is clear and honest; keep that voice.

## Shared rules for optimistic updates

Written once in Phase 1 as a small helper, then used everywhere.

- **Pattern A, via the UI** (send message, add note, add phone): render the pending item from
  `mutation.variables` / `useMutationState`, faded with a "Sending" state; on error keep it
  with "Not sent. Retry", reusing the same idempotency key.
- **Pattern B, via the cache** (status, assignee, read state, toggles, tags, reorder):
  `onMutate` → `cancelQueries` → snapshot → `setQueryData` on **every** affected key (list +
  detail + counts) → `onError` restore + error toast → `onSettled` invalidate.
- **Live updates:** while a mutation for an entity is pending, SSE hints for that entity do not
  trigger a refetch; `onSettled` refetches once.
- **Version conflicts:** resources with a `version` field (e.g. automation rules) roll back on
  409 and show "Changed by someone else. Showing the latest."
- **Never optimistic:** starting or cancelling a bulk run, contact merge, CSV import start,
  removing users, role and permission changes, MFA and security settings, WhatsApp connect or
  disconnect, platform kill switches and DLQ replay. These get a clear pending state and, where
  irreversible, a confirmation dialog.

---

## Phase 1: Foundations, design system and app shell

**Goal:** one visual language and one set of components, a modern app frame that works from
phone to wide screen, and the plumbing for optimistic updates and toasts. Every existing screen
keeps working and immediately looks better because it is built on the shared pieces.

### Scope

**Design tokens (`globals.css`, Tailwind v4 `@theme`)**

- Colour: OKLCH neutral scale (12 steps), one accent, semantic tokens (`--color-surface`,
  `--color-surface-raised`, `--color-border`, `--color-text`, `--color-text-muted`,
  `--color-accent`, `--color-success/warning/danger/info`, `--color-whatsapp`). Light and
  dark values from the same tokens; theme follows the system with a manual override.
- Type: Inter Variable bundled through npm (CSP blocks font CDNs), `tnum` for numbers and
  times, a 6-step scale (12/13/14/16/20/24 px) with fixed line heights.
- Spacing on a 4 px grid, radius scale (4/6/8/12), 3 elevation shadows, focus ring token.
- Motion tokens: durations 100/150/200/250 ms, ease-out for enter, ease-in for exit, and a
  global `prefers-reduced-motion` rule that shortens them to ~1 ms.

**Component kit (`components/ui/`)**, from shadcn/ui on Base UI, restyled to the tokens:
Button (with spinner that keeps width, icon buttons, sizes), Input, Textarea (auto-grow),
Select, Combobox, Checkbox, Switch, Radio group, Field (label, hint, error), Badge, Avatar
(initials fallback), Tooltip, Popover, Dropdown menu, Dialog, AlertDialog, Sheet (drawer),
Tabs, Skeleton, Empty state, Data table shell (sticky header, row selection, pagination),
Toast (Sonner), Kbd, Page header, Section card.

**App shell**

- Sidebar with icons (lucide), grouped: Workspace (Inbox, Contacts, Bulk messaging,
  Automations, Reports), then Settings; a separate Platform group for operators. Collapses to
  an icon rail; becomes a drawer below 1024 px. Unread inbox count on the Inbox item.
- Top bar: organization switcher as a menu, notification bell as a popover with the latest
  items, user menu (profile, my security, theme, sign out).
- Command palette (⌘K / Ctrl+K): go to any page, switch organization, toggle theme. Phase 2
  adds inbox actions to it.
- Skip link, per-route page titles (`<title>`) on all 32 routes, a proper 404 page, and an
  error boundary per area with a "Try again" button.

**Data and feedback plumbing**

- `useOptimisticMutation` helper implementing patterns A and B above.
- Global toast host; `errorMessage()` reused for error toasts.
- Replace all 8 `window.confirm()` calls with AlertDialog (names the item, outcome-labelled
  buttons).
- Replace the text "Loading…" with skeletons in the shell and page headers.

**Screens touched:** all 32 pick up the new shell and components; the dashboard home copy is
fixed (it still says features "arrive in the next phases").

**Optimistic targets in this phase** (small, safe, prove the helper):
notification mark read / mark all read (bell count and list together), notification
preferences toggles.

### Acceptance criteria

- No hard-coded `gray-*`/`red-*` utility classes left in `features/` (lint rule or grep check
  in CI); colours come from tokens.
- Light and dark themes both pass WCAG AA contrast for text and UI components.
- Every interactive element is at least 24×24 px or spaced to meet WCAG 2.5.8.
- Keyboard: every page usable with Tab/Shift+Tab/Enter/Escape; ⌘K opens the palette; focus
  is never fully hidden behind the top bar or toasts.
- Works at 360 px, 768 px, 1280 px and 1920 px widths with no horizontal scroll.
- All existing Vitest tests pass (updated where accessible names change on purpose); new tests
  for the optimistic helper (success, rollback, hint during pending).
- Static export still builds; CSP unchanged (no new external origins).

### Risks

- **Big visual diff touching every file.** Mitigation: land tokens + components first, then
  swap screens area by area in small PRs.
- **New dependencies** (shadcn/Base UI primitives, lucide-react, sonner, cmdk,
  @fontsource-variable/inter). Mitigation: owner approves the list before install; all are
  bundled and CSP-safe. `cmdk` uses Radix Dialog; check whether a Base UI palette avoids it.
- **Tests that query by text** like "Please wait…" or "Loading…". Mitigation: keep
  `aria-busy` and `role="status"` semantics, update assertions in the same PR.

### What Phase 1 delivered

The owner left the open decisions below to the builder. The picks:

| Decision | Pick |
| --- | --- |
| Component foundation | Base UI (`@base-ui/react`) primitives, wrapped in our own `components/ui/` files in the shadcn style. No shadcn CLI, no Radix. |
| Visual direction | Neutral graphite. WhatsApp green only on WhatsApp things (the inbox unread pill). |
| Dark mode | In Phase 1, with a corner switch (below). |
| Animation | CSS only. No `motion`. |
| Product mark | The "CloudCode" wordmark plus a small chat-bubble mark in the sidebar and on sign-in. |
| Charts (Phase 3) | Not decided yet. |

**New packages (4, exact versions):** `@base-ui/react` 1.9.0, `lucide-react` 1.94.0,
`sonner` 2.0.8, `@fontsource-variable/inter` 5.3.2. `cmdk` was left out: the ⌘K palette is a
Base UI dialog with a combobox input and a listbox, so there is no Radix dependency. Fonts are
bundled into the static export, so the CSP needs no new origin.

**Theme switch.** `lib/theme/theme.ts` keeps the preference (`light`, `dark` or `system`,
default `system`) in localStorage under `cc-theme`. An inline script in `<head>` sets the
`dark` class before the first paint, so there is no flash of the wrong theme. The button in
the top-right corner of the top bar (and of the sign-in pages) flips light and dark; the user
menu and the palette also offer "Match system". The new theme sweeps in diagonally from the
top-right corner to the bottom-left over 1.1 s, using the View Transitions API and a
`clip-path` polygon (rules under `theme-sweep` in `globals.css`). Without View Transitions,
or with reduced motion, it switches instantly.

**Built:** colour, type, radius, shadow and motion tokens for both themes; the component kit
(Button, Input, Textarea with auto-grow, NativeSelect, Field, Checkbox, Radio, Switch, Badge,
CountBadge, Avatar, Tooltip, Popover, Menu, Dialog, Sheet, confirm dialog, Tabs, Table,
Skeleton, Empty state, Card, Section card, Kbd, Page header, toasts); the grouped sidebar with
icons, which collapses to a remembered icon rail and becomes a drawer below 1024 px; the top
bar with organization menu, notification popover, account menu and theme switch; the ⌘K
palette (pages, organization switch, theme); skip link, per-route tab titles, a 404 page and an
error boundary for the signed-in area; `useOptimisticMutation` (patterns A and B, rollback
with a toast, 409 message, deferred live hints); notification mark read, mark all read and
preference toggles made optimistic; all 8 `window.confirm()` calls replaced with dialogs that
name the item; every page moved to the semantic colour tokens, with a test
(`app/__tests__/design-tokens.test.ts`) that fails on raw Tailwind palette classes.

**Left for later phases:**

- Unread inbox count on the sidebar's Inbox item: there is no inbox unread endpoint yet (only
  the notifications count). Needs an API; fits Phase 2.
- Combobox and the full data table shell (sticky header, row selection, pagination): only a
  basic `Table` exists. Build them in Phase 3 with the screens that need them.
- Most screens keep their old layouts; they only picked up the tokens, the shell and the
  shared form pieces. Restyling each screen is Phases 2 and 3.
- Not yet measured: WCAG AA contrast of both themes with a tool, target sizes, and the
  360/768/1280/1920 px check in a real browser. The theme sweep is covered by unit tests,
  not by a real browser.

---

## Phase 2: Inbox, the core workflow

**Goal:** the inbox feels like a native chat app: full height, instant, keyboard-driven, and
reliable under live updates and slow networks.

### Scope

**Layout**

- Full-height three panes: list (with queue tabs Mine / Unassigned / All and a compact filter
  bar), conversation, and a collapsible details panel (contact, tags, team, assignee,
  automation state, history). `[` and `]` toggle the side panels; on tablets the details
  panel is a sheet; on phones list and conversation are separate screens with a back button.
- The page header shrinks to a slim bar; the live status becomes a small dot with a tooltip
  ("Live", "Reconnecting…") instead of a text badge.

**Conversation list**

- Rows: avatar with initials, name, last message preview, time (tabular), unread count,
  assignee avatar, status dot. Clear selected and hover states.
- Virtualised with TanStack Virtual; "load more" by cursor instead of a fixed 100.
- Skeleton rows while loading; friendly empty states per queue ("Nothing assigned to you").

**Conversation**

- Timeline virtualised with `anchorTo: 'end'`, follows new messages only when already at the
  bottom, "Jump to latest" button with new-message count, "Load older" keeps scroll position.
- WhatsApp-style bubbles: inbound left, outbound right with the WhatsApp tint, day separators,
  grouped consecutive messages, delivery ticks (sent / delivered / read / failed with reason),
  image and document previews with a lightbox, internal notes in a distinct amber style,
  system events as small centred lines.
- Header: name, phone, status control (Open / Pending / Resolved as a segmented control),
  assignee combobox (searchable, "Assign to me"), team menu, automation take-over toggle.

**Composer**

- Pinned to the bottom, auto-growing textarea, Enter to send and Shift+Enter for a new line
  (setting to swap), attachment chip with file name and size, drag-and-drop **and** a button
  (WCAG 2.5.7).
- Reply / Note tabs in the same composer (like Intercom) instead of a separate note form.
- 24-hour window: a clear banner when closed, with the template picker as a searchable
  combobox that previews the filled template before sending.

**Keyboard and palette**

- J/K next/previous conversation, R reply, N note, A assign, E resolve, Shift+E reopen,
  U mark unread if the API allows, `?` shows a shortcut sheet. Shortcuts are off while typing
  in a field.
- ⌘K gains conversation actions and "Find conversation by name or number".

**Optimistic targets**

| Action | Pattern | Visible result before the server answers |
| --- | --- | --- |
| Send text / media / template | A | Bubble appears at once with a clock; ticks update from the server; failure shows "Not sent. Retry" (same idempotency key). Media shows upload progress. |
| Add internal note | A | Note appears in place. |
| Change status | B | List row, header and queue counts update; resolving moves to the next conversation and shows an Undo toast. |
| Assign / take / give back | B | Assignee avatar updates in row and header; row leaves "Unassigned" queue with Undo. |
| Move team | B | Team label updates in row and details panel. |
| Mark read on open | B | Unread badge and sidebar count clear at once. |
| Take over / resume automations | B | Toggle flips; banner text updates. |

### Acceptance criteria

- Sending a message shows it in the timeline within one frame of pressing Enter, measured in a
  test with a delayed mock API.
- A failed send never loses the text; retry does not create a duplicate (idempotency key
  reused, covered by a test).
- An SSE hint arriving during a pending status change does not flicker the old value (test).
- Inbox with 2,000 conversations and a conversation with 5,000 messages scrolls smoothly; INP
  under 200 ms for selecting a conversation and sending (Chrome DevTools, 4× CPU throttle).
- Full inbox flow works with keyboard only; screen reader announces new messages politely
  (`aria-live`), not every refetch.
- Mobile (360 px): list → conversation → back works; composer stays above the on-screen
  keyboard.

### Risks

- **Pagination APIs.** "Load older messages" and cursor paging for conversations need cursor
  support on `/messages` and `/conversations` (`next_cursor` exists in the schema; confirm the
  backend honours it for these endpoints).
- **Mark unread** has no endpoint today; ship without it or add one.
- **Undo for resolve/assign** is a second normal API call (set the old value back); acceptable
  because both are already allowed for the user.
- **Live update races.** Mitigated by the shared helper and dedicated tests.

### What Phase 2 delivered

Code lives in `frontend/src/features/inbox/`.

- **Layout** (`inbox.tsx`): full-height panes. The list has queue tabs (Mine / Unassigned /
  All) and a Filters popover (status, team, unread only); the live state is a dot with a
  tooltip. The details panel sits beside the conversation on wide screens (80 rem and up) and
  opens as a sheet below that; on phones the list and the conversation are separate screens
  with a back link.
- **List** (`conversation-list.tsx`): virtualised rows with avatar, status dot, preview, time,
  unread pill or assignee avatar; cursor paging (`useInfiniteQuery`, 50 per page) that loads
  more near the end and with a button; skeletons; an empty state per queue.
- **Timeline** (`message-timeline.tsx`, `bubbles.tsx`, `timeline.ts`): virtualised with
  `anchorTo: "end"` and `followOnAppend`, so it follows new messages only at the bottom;
  "Load older" by cursor (button plus auto near the top); "Jump to latest" with a new-message
  count; WhatsApp-style bubbles with day separators, grouping, delivery ticks and the failure
  reason; amber notes; centred event lines; media as a chip with a Download button. New
  inbound messages are announced through one polite `aria-live` region.
- **Composer** (`composer.tsx`): Reply / Note tabs, auto-growing field, Enter sends (a switch,
  kept in `localStorage`), ⌘/Ctrl+Enter always sends, attach by button or drag and drop. When
  the 24-hour window is closed: a banner and a searchable template combobox with fields and a
  live preview.
- **Header** (`conversation-view.tsx`): status as a segmented control, a searchable assignee
  popover with "Assign to me" and "Unassign", Take it / Give back, a Move to team menu, the
  automations switch, and the details toggle.
- **Optimistic**: send and notes use pattern A (the bubble shows at once with "Sending";
  a failure shows "Not sent." with Retry, which reuses the same idempotency key and the
  already-uploaded file, and Discard). Status, assign, team, take over, resume and mark read
  use pattern B and share one mutation key, so a live hint that arrives mid-change refreshes
  messages and notes but not the lists or the conversation (`live.ts`, `handleHint`).
  Resolving moves to the next conversation and offers Undo.
- **Keyboard** (`shortcuts.ts`): J/K, R, N, A, E, Shift+E, `[` `]` and `?` (shortcut sheet);
  off while typing, with a modifier held, or inside a dialog or menu. ⌘K lists the
  conversation actions and "Find conversation: …" for every loaded conversation
  (`app-shell/page-commands.ts`).
- **Tests**: `__tests__/inbox.test.tsx` (send shows at once, retry keeps the key, status rolls
  back on 409, unread clears at once, keyboard) and `__tests__/inbox-logic.test.ts` (grouping,
  ticks, filters, cache patches, live-hint deferral, keys). Frontend total: 137.

Left out, and why:

- **Mark unread (U):** no endpoint.
- **Image previews and lightbox:** the media endpoint gives a short-lived download link only,
  never an inline view, so media stays a download chip. Needs a preview endpoint.
- **Upload progress:** the upload is one `fetch`; progress needs XHR or a streamed upload.
- **Sidebar unread count:** no count API (as in Phase 1).
- **Find conversation** searches the loaded rows only; a server search needs an API.
- **Not measured:** INP and smooth scrolling at 2,000 conversations / 5,000 messages, and the
  360 px phone and on-screen keyboard check. Playwright cannot download a browser in the
  build sandbox, so there was no real-browser run; this needs a manual pass.

---

## Phase 3: Every other screen, and polish

**Goal:** bring the remaining screens up to the inbox's standard, then run quality gates so the
whole product feels finished.

### Scope by area

- **Home dashboard:** a real start page: "My open conversations", unassigned count, today's
  messages in/out, running bulk sends with progress, and a setup checklist (connect WhatsApp,
  invite team, turn on 2-step verification) that disappears when done.
- **Contacts:** data table with search, column filters (tags, fields), row selection and bulk
  tag, sticky header, cursor paging with skeleton rows. Contact detail as a side sheet from the
  list (and full page via URL). Import as a 4-step wizard with a progress bar and an error
  report that can be downloaded; duplicates as a side-by-side compare before merge (merge stays
  confirmed, never optimistic). Fields and tags managed inline.
- **Bulk messaging:** job editor as steps (audience → message → schedule → review) with a live
  WhatsApp-style preview of the message and the recipient count; runs list with progress bars
  and status badges; run detail with recipient table and filters. Start and cancel are confirmed
  and never optimistic.
- **Automations:** rule list with an on/off switch and reorder by drag **and** Move up/down
  buttons; rule editor rewritten as a readable "When … If … Then …" builder with a test panel;
  execution log as a filterable table.
- **Reports:** KPI tiles with tabular numbers and period comparison, small line and bar charts,
  date range picker, export button. Chart library is an open decision (see below).
- **Notifications:** full page list grouped by day, filters, read/unread.
- **Settings:** one consistent layout (left section nav, content cards, sticky save bar for
  forms). Users and teams as tables with menus per row; invite as a dialog. WhatsApp accounts
  with clear connection health. Audit logs as filterable tables.
- **Platform operator pages:** same table and badge system; kill switches and DLQ replay keep
  strong confirmations.
- **Auth pages:** centred card with the product mark, password visibility toggle, paste and
  password-manager friendly (WCAG 3.3.8), clear MFA step.
- **System status:** status list with coloured dots and last-checked time.

**Optimistic targets**

| Screen | Action | Pattern |
| --- | --- | --- |
| Automations | Turn rule on/off | B (rolls back on 409 version conflict) |
| Automations | Reorder rules | B (list reorders at once) |
| Contacts | Add/remove tag on one or many contacts | B |
| Contacts | Edit name or custom field inline | B |
| Contacts | Add phone number | A |
| Contacts | Create/rename tag or field | B |
| Notifications | Read state on the full page | B (from Phase 1 helper) |
| Settings | Organization name and profile fields | B |

**Polish and quality gates**

- Consistent empty, error and "no permission" states on every screen.
- Automated accessibility checks (axe in Vitest for key screens) plus a manual keyboard and
  screen-reader pass (VoiceOver or NVDA) on the top 10 flows.
- Visual regression screenshots (light and dark) for the main screens, if the team wants that
  extra CI time.
- Performance budget: JS per route, INP ≤ 200 ms on the inbox, contacts table and job editor.
- Copy review: one voice, sentence case, no jargon.

### Acceptance criteria

- No screen still uses the old `form.tsx`/`page.tsx` building blocks or raw grey utilities.
- Every list in the app has loading skeletons, an empty state and an error state with retry.
- No `window.confirm()` left; every irreversible action names the item and the consequence.
- axe reports no serious or critical issues on the checked screens in both themes.
- All flows from the launch checklist pass at 360 px and 1280 px.

### Risks

- **Scope.** Many screens. Mitigation: one PR per area, each shippable on its own.
- **Reports charts** add a dependency and may need new aggregate endpoints.
- **Rule editor rewrite** is the most complex form in the app (691 lines today); keep its
  logic module (`rule-form.ts`) and tests, change only presentation.

### What Phase 3 delivered

One draft PR (#14), in two parts; what is left is listed after it.

- **Load errors** (`components/ui/query-error.tsx`): every failed list or page load outside
  the inbox now says what could not load, shows the reason, and has a Retry button
  (`QueryError`), in place of a bare error line.
- **Home** (`features/home/home.tsx`): setup checklist (connect WhatsApp, invite a teammate,
  turn on 2-step verification) with a progress bar, shown only for steps the person can act on
  and hidden when all are done; "Open and assigned to you" and "Open and unassigned" tiles from
  the first page of the inbox list (shown as "50+" past one page); running bulk sends; the
  shortcuts from before.
- **Automations** (`features/automation/rules.tsx`, `api.ts`): rules as numbered cards with a
  When / If / Then summary, an on/off switch and Move up / Move down buttons. Both are
  optimistic (pattern B, one mutation key and scope per organization); a 409 puts the rule
  back and says it was changed by someone else. Edit and Delete sit in a menu per rule.
- **Contacts** (`features/contacts/contact-list.tsx`): the table kit with avatars, tag badges,
  skeleton rows, a search box with role `search`, an "Add contact" dialog, and empty states
  that tell "no contacts yet" apart from "nothing matches" (with a button that clears the
  search and tag).
- **Notifications**: the full page groups by day (Today, Yesterday, then dates), reusing the
  inbox's day logic.
- **Bulk job editor**: the message preview is now a WhatsApp-style bubble filled with sample
  values (`previewValues`): the contact's name as "[Contact name]", a field as its label.
- **Auth**: every password field has a show/hide button (`PasswordInput`, `aria-pressed`),
  so pasting and password managers keep working (WCAG 3.3.8).
- **System status**: a summary heading, coloured dots, "Working" / "Unavailable" per check,
  "Check again", and the last-checked time.
- **Accessibility checks** (`app/__tests__/accessibility.test.tsx`): axe runs on sign in, home,
  contacts, automations, notifications and system status, in the light and the dark theme,
  and fails on any serious or critical finding. All pass. jsdom does no layout, so axe's
  colour-contrast rule is off there; contrast is covered by the token test and needs a browser.

Part 2:

- **Reports** (`features/reports/reports.tsx`, `components/ui/bar-chart.tsx`): KPI tiles with
  "+N% vs previous period" (green when better; for response times lower is better), quick
  period buttons, bar charts for messages and conversations per day, the numbers per day in a
  collapsible table, and "Export CSV". The chart is a small dependency-free component (CSS
  bars, `role="img"` with a text summary), so the chart library decision below can wait.
  CSV cells that start like a formula get a leading apostrophe (`lib/csv.ts`).
- **Settings** (`features/settings/*`): an overview page of setting cards; organization
  details in a card with a sticky save bar (`components/ui/save-bar.tsx`: shown only when
  something changed, with Discard) and an optimistic save; users as a table with avatars,
  status badges, a role select per row and a menu for remove or reactivate, invites in a
  dialog; teams as cards with a menu (rename in a dialog, make default, archive), so no
  browser `prompt` is left.
- **Contacts, bulk tag:** tick rows (or the whole page) and add or remove a tag on all of
  them at once from a bar above the table. The API has no bulk endpoint, so `useBulkTag`
  sends one tag update per contact in turn, optimistically, and refetches after.
- **Contacts, import:** four steps (Upload, Match columns, Review, Import) with a stepper
  (`components/ui/stepper.tsx`); Review shows what the first rows would do before Start;
  Back keeps the choices; a finished import can download its failed rows as a CSV.
- **Bulk job editor:** four steps (Details, Message, Audience, Review). Each step checks only
  its own fields before Next; Review sums up the job and checks the audience by itself. An
  existing job opens with every step reachable from the stepper. There is no schedule step:
  jobs run when started from the list, and the API has no schedule field.
- **Automation rule editor:** a When / If / Then builder. A one-line summary of the rule
  under the title, conditions joined by "and", numbered actions joined by "then" with Move
  up / Move down, add menus in place of a type select, and cooldown, dry run and on/off in
  a "Safety" card. Field labels and the saved shape are unchanged.
- **Accessibility checks** now also cover reports, users, teams, the rule editor, the bulk
  job editor and the contact import.
- **Tests**: frontend total 193.

Left out, and why:

- **Contacts:** inline edit of name and fields, the contact as a side sheet, and the
  side-by-side duplicate compare. Each is a sizeable change of its own.
- **Bulk:** runs with progress bars need recipient counts in the run summary API, which it
  does not return.
- **Automations:** drag to reorder (the buttons cover keyboard and touch).
- **Platform operator pages:** not restyled yet.
- **Home:** "today's messages in and out" needs a reports endpoint for today; exact inbox
  counts need a count API.
- **Not measured:** visual regression screenshots, the JS-per-route and INP budget, the 360 px
  check and a screen-reader pass. Playwright cannot download a browser in the build sandbox,
  so these need a manual pass or a CI job with a browser.

---

## Open decisions for the owner

1. **Component foundation:** shadcn/ui on Base UI (recommended, now its default) or on Radix.
2. **Visual direction:** neutral graphite UI with WhatsApp green kept for WhatsApp things
   (recommended, reads premium and calm), or a brand-forward green theme.
3. **Dark mode:** in Phase 1 (recommended; cheap once tokens exist) or later.
4. **Animation library:** CSS only (recommended) or add `motion` for list reordering and
   layout animation.
5. **Charts for Reports (Phase 3):** a small library such as Recharts, or hand-built SVG for a
   few simple charts.
6. **Product mark:** keep the "CloudCode" wordmark, or design a simple logo mark for the
   sidebar and sign-in page.

## Rough size

| Phase | Main work | Suggested PRs |
| --- | --- | --- |
| 1 | Tokens, ~25 components, shell, palette, optimistic + toast helpers, confirm dialogs | 4–6 |
| 2 | Inbox layout, virtual lists, bubbles, composer, shortcuts, 7 optimistic actions | 4–5 |
| 3 | 9 screen areas, 8 optimistic actions, quality gates | 8–10 |

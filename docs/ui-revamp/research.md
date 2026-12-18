# UI/UX revamp: audit and research

Status: research only, nothing built yet. Written 18 Dec 2026 against `main` at `fc01142`.
The plan that follows from this is in [roadmap.md](roadmap.md).

Goal from the owner: a clean, premium, very easy to use interface across the whole site, with
optimistic updates and small UI enhancements, and **restrained** animation.

---

## 1. Where the frontend stands today

### 1.1 Stack and constraints (these stay)

| Item | Today | What it means for the revamp |
| --- | --- | --- |
| Framework | Next.js 16.5, React 19.3, `output: "export"` | Static files only. No server components that fetch data, no Server Actions. Everything is client-side. |
| Data | TanStack Query v5 + `apiFetch` | Good base for optimistic updates. Query keys already start with `organizationId`. |
| Styling | Tailwind v4, CSS-first `@theme` | Design tokens can live in `globals.css` with no config file. |
| Hosting | Caddy with a strict CSP (`default-src 'self'`, `style-src 'self' 'unsafe-inline'`) | **No font or icon CDNs.** Fonts must be bundled (npm package or local files). |
| Live data | SSE "hints" → `invalidateQueries` on `[orgId, "inbox"]`, 60 s fallback poll | Invalidations must not wipe out an optimistic change that is still in flight. |
| Tests | Vitest + Testing Library, queries by role and text | Keep accessible names stable, or update tests in the same PR. |

### 1.2 Screens (32 routes)

- **Auth (4):** login, forgot password, reset password, accept invitation.
- **Workspace (17):** dashboard home, inbox, contacts (list, view, import, fields, duplicates),
  bulk messaging (jobs, edit, run, runs), automations (rules, edit, log), reports,
  notifications, system status.
- **Settings (8):** organization, users, teams, WhatsApp accounts, audit log, support access,
  my security, and the settings index.
- **Platform operator (3):** organizations, operations, platform audit.

### 1.3 What the audit found

**Visual design**

- There is no design system. The whole shared UI is two files: `components/ui/form.tsx`
  (TextField, SelectField, Button, FormError, Notice) and `components/ui/page.tsx`
  (PageHeader, Loading, PermissionDenied).
- Colours are hard-coded Tailwind greys (`text-gray-600` alone appears 76 times). There are only
  two tokens (`--background`, `--foreground`). No dark mode.
- No icons anywhere (zero `<svg>` in the app). Navigation is a plain list of 12 text links.
- Typography is the system font stack with no type scale; headings are `text-2xl` and
  everything else is default size.
- Buttons swap their label to "Please wait…" while busy, so the button changes width and the
  user loses the context of what they pressed.

**Layout and responsiveness**

- The sidebar is a fixed `w-60` column with no collapse and no mobile version. Only 10
  responsive classes exist in the whole app, so phones and small laptops get a squeezed layout.
- The inbox is a two-column grid inside a padded page, so the conversation timeline is capped
  at `max-h-[60vh]` and the composer, note form and contact panel all stack below each other.
  It does not use the full height of the screen like a real chat tool.
- The dashboard home still says "Inbox, Bulk Messaging, Contacts and Automations arrive in the
  next phases", which is no longer true.

**Data, loading and feedback**

- Loading is a text "Loading…" everywhere. No skeletons, so content jumps when it arrives.
- Errors are inline red text. There is no toast system, so success feedback is a green
  `Notice` box that stays on the page.
- 8 destructive actions use `window.confirm()` (delete rule, delete tag, cancel bulk run,
  merge contacts, archive bulk job, remove user, archive team, disconnect WhatsApp). The
  browser dialog looks out of place next to a styled app and cannot explain consequences well.
- **Optimistic updates: none in the user-facing sense.** There are 66 `useMutation` calls. A
  few write the server's answer into the cache with `setQueryData` after success (settings,
  notification preferences, bulk run), but nothing updates the screen before the server
  answers. In the inbox every action (`setStatus`, `assign`, `send`, `addNote`, `markRead` …)
  waits for the server and then invalidates the whole inbox.
- Sending a message disables the composer until the request finishes. The message only appears
  after the refetch, so a slow network makes sending feel broken.
- The conversation list and timeline both load `limit=100` and render every row; there is no
  virtualisation and no "load older messages".

**Accessibility (good base, gaps to close)**

- Good: visible `:focus-visible` outline, labelled fields, `role="alert"`/`role="status"`,
  `aria-current` in navigation, tabs with `role="tab"`.
- Gaps: small click targets (e.g. "Sign out" is underlined text), no skip link, no
  `prefers-reduced-motion` handling (not needed yet, but will be once motion is added), no
  keyboard shortcuts, page `<title>` only set on 5 of 32 routes.

**Strengths to keep**

- Clean feature folders (`features/<area>/api.ts` + screens), typed API from OpenAPI, query
  keys that are easy to target, idempotency keys on message sends, honest plain-English copy,
  and permission-aware navigation. The revamp is a presentation and interaction layer change;
  the data layer is in good shape.

---

## 2. What "premium B2B SaaS" means in practice

These are the patterns that make tools like Linear, Intercom and Front feel fast and calm.

### 2.1 Calm visual system

- **Few colours, used with meaning.** Linear rebuilt its themes in LCH (a perceptually even
  colour space) and cut each theme down to three inputs: base colour, accent and contrast.
  It also used less blue in the chrome for a more neutral look. [Linear: How we redesigned the
  Linear UI](https://linear.app/now/how-we-redesigned-the-linear-ui)
- **For us:** a neutral grey base in OKLCH (Tailwind v4's native colour space), one brand
  accent, and status colours (success, warning, danger, info) only where they carry meaning.
  WhatsApp green belongs on WhatsApp-specific things (outbound bubbles, "connected" states),
  not on every button.
- **One typeface, a strict scale.** Linear uses Inter for UI text and Inter Display for
  headings. Inter is free (SIL OFL 1.1), variable (weights 100–900) and has tabular numbers
  (`tnum`), which keep counts and times aligned in tables. [Inter](https://rsms.me/inter/)
  Our CSP blocks font CDNs, so it must be bundled (for example `@fontsource-variable/inter`).
- **Density with hierarchy.** Reduce visual noise in the chrome (sidebar, headers, filters) so
  the content stands out; align icons, labels and buttons on one grid. [Linear](https://linear.app/now/how-we-redesigned-the-linear-ui)

### 2.2 Layout

- An "inverted L" app frame: sidebar on the left, a header across the top of the content, and
  the content filling the rest. Side panels hold metadata. (Linear's structure, same source.)
- Inbox tools use three panes: queues/filters, conversation list, conversation, plus an
  optional details panel. The conversation uses the full height, with the composer pinned to
  the bottom.

### 2.3 Speed you can feel

- **Response time limits** (Nielsen Norman Group): under **0.1 s** feels instant and like the
  user caused it; under **1 s** keeps the train of thought; past **10 s** attention is lost.
  [NN/g: Response Times](https://www.nngroup.com/alertbox/response-times.html)
  Network calls to our API will often be 150–600 ms, so the only way to stay under 0.1 s for
  common actions is to update the screen first: optimistic updates.
- **Skeletons** for page and list loads in the 1–10 s band, shaped like the content that will
  arrive, so nothing jumps. Spinners only for small inline waits. Progress bars only for long
  jobs with a known total (CSV import, bulk run). [NN/g: Skeleton screens](https://nngroup.com/articles/skeleton-screens/)
- **Interaction to Next Paint (INP)** is the Core Web Vital for responsiveness: good is
  **≤ 200 ms** at the 75th percentile. [web.dev: INP](https://web.dev/articles/inp)
  Long lists (inbox, contacts, timelines) are the main risk, which is why virtualisation is in
  the plan.

### 2.4 Optimistic updates (TanStack Query v5)

TanStack documents two ways. [TanStack Query: Optimistic Updates](https://tanstack.com/query/v5/docs/framework/react/guides/optimistic-updates)

1. **Via the UI:** render `mutation.variables` as a temporary item while `isPending`. No cache
   changes, no rollback. On failure the variables are still there, so the item can show
   "Failed, retry" and call `mutate(variables)` again. Best when **one place** shows the
   result. `useMutationState` + a `mutationKey` lets another component see pending items.
2. **Via the cache:** in `onMutate`, `cancelQueries` for the key, snapshot the old data, write
   the new data with `setQueryData`, return the snapshot; in `onError` restore it; in
   `onSettled` invalidate. Best when **several places** show the same data (for example a
   conversation's status shows in the list row, the header and the counts).

**How this maps to us**

| Action | Pattern | Why |
| --- | --- | --- |
| Send message, add note | Via the UI (pending bubble) | Only the timeline shows it; keeps the idempotency key for a safe retry. |
| Status, assign, move team, mark read, take over | Via the cache | Shown in the list row, header, counts and filters at once. |
| Notification read / read all | Via the cache | Bell count and list must agree. |
| Toggle automation rule on/off, edit tags | Via the cache | Small, reversible, frequent. |

**Our special case: live hints.** Every SSE hint calls `invalidateQueries` on the whole inbox.
If a refetch lands while a mutation is in flight, it can briefly overwrite the optimistic value
with the old server value (a flicker back). The fix is the documented `cancelQueries` in
`onMutate`, plus skipping hint-driven refetches for a conversation while a mutation for it is
pending (`queryClient.isMutating({ mutationKey })`), then refetching once in `onSettled`.

**When not to be optimistic.** Anything that reaches many customers, costs money, cannot be
undone or changes security: starting or cancelling a bulk run, merging contacts, removing a
user, changing roles, connecting or disconnecting a WhatsApp account, MFA. These keep a clear
pending state and a confirmation step.

### 2.5 Undo over "Are you sure?"

NN/g: confirmations for routine actions train people to click through; use them only for
serious, irreversible consequences, name the item and the consequence, and label buttons with
the outcome ("Delete tag", "Keep tag"), not "Yes/No". Prefer undo where possible.
[NN/g: Confirmation dialogs](https://www.nngroup.com/articles/confirmation-dialog/)

**For us:** actions the API can reverse (resolve or reopen a conversation, assign, pause an
automation rule) act at once and show a toast with **Undo**. Where the API has no reverse call
(for example archiving a bulk job or team today), we keep a confirmation until one exists. Irreversible ones (merge contacts, cancel a running bulk
send, remove a user) get a styled confirmation dialog that names the item and the effect.

### 2.6 Keyboard and command palette

Intercom's inbox has ⌘K for actions and navigation plus single-key shortcuts that work outside
the composer: J/K previous/next conversation, A assign, R reply, N note, Z snooze, X select,
`[` and `]` toggle side panels. [Intercom: Command-K in the inbox](https://www.intercom.com/help/en/articles/6272267-how-to-use-command-k-in-the-inbox)

`cmdk` is an unstyled, accessible command menu that filters and sorts automatically; its
dialog version is built on Radix Dialog. [cmdk](https://www.npmjs.com/package/cmdk)

### 2.7 Motion: purposeful and small

Atlassian's motion tokens give a good, restrained default set:
[Atlassian: Applying motion](https://atlassian.design/foundations/motion/applying-motion)

- Durations: 50 ms hover, 100 ms press/quick exit, 150 ms small entrance (popover), 200 ms
  medium exit, 250 ms medium entrance (modal), 400 ms page-level.
- Ease-out for entering, ease-in for exiting, ease-in-out for moving in place. Exits are
  shorter than entrances.
- Animate only `transform` and `opacity`; one or two properties at a time; show errors,
  confirmations and focus **without** delay; move focus at the start of an animation.

Reduced motion: honour `prefers-reduced-motion: reduce`. Reduce rather than remove: keep
feedback, skeletons and loading states, drop slides, zooms and parallax. Shorten durations to
about 1 ms rather than `animation: none`, which can break `animationend` listeners.
[web.dev: prefers-reduced-motion](https://web.dev/articles/prefers-reduced-motion)

**Our motion budget:** fades and 4–8 px slides for menus, dialogs, toasts and new messages;
no page transitions, no bouncing, no parallax, no animated backgrounds.

### 2.8 Accessibility: WCAG 2.2 AA

WCAG 2.2 adds criteria that matter for a dense dashboard:
[W3C: What's new in WCAG 2.2](https://w3.org/WAI/standards-guidelines/wcag/new-in-22/)

- **2.4.11 Focus Not Obscured (AA):** a focused item must not be fully hidden by sticky
  headers, toasts or the pinned composer.
- **2.5.7 Dragging Movements (AA):** anything draggable (for example reordering automation
  rules) needs a non-drag alternative such as "Move up/down".
- **2.5.8 Target Size (AA):** pointer targets at least 24×24 CSS px, or enough spacing.
- **3.3.7 Redundant Entry (A):** multi-step flows (CSV import, bulk job editor) must not ask for
  the same information twice.
- **3.3.8 Accessible Authentication (AA):** no cognitive tests at sign-in; allow paste and
  password managers (relevant to the login and MFA screens).
- 4.1.1 Parsing was removed.

### 2.9 Long lists

TanStack Virtual has first-class chat support: `anchorTo: 'end'` keeps the view at the latest
message, `followOnAppend` follows new messages only if the user is already at the bottom,
prepending older messages keeps the scroll position when items have stable keys (message IDs),
and `isAtEnd()` can drive a "Jump to latest" button. Sizes are measured per item, so media and
long messages work. [TanStack Virtual: Chat](https://tanstack.com/virtual/latest/docs/chat)

---

## 3. Component foundation options

The app needs about 20 accessible primitives it does not have (dialog, alert dialog, dropdown
menu, popover, tooltip, combobox, tabs, toast, sheet/drawer, checkbox, switch, avatar, badge,
skeleton, data table, command palette). Building these by hand is slow and error-prone.

| Option | Pros | Cons |
| --- | --- | --- |
| **shadcn/ui on Base UI** (recommended) | Code is copied into the repo, so we own and restyle it; Tailwind v4 + OKLCH tokens; Base UI became the shadcn default in July 2026 and Radix is still supported. [shadcn changelog](https://ui.shadcn.com/docs/changelog/2026-07-base-ui-default) | `cmdk` uses Radix Dialog, so the palette may pull in one Radix package (to check during Phase 1). |
| shadcn/ui on Radix | Most examples and community blocks target it. | No longer the default for new projects. |
| Hand-rolled on native `<dialog>` and popover API | No dependencies. | Weeks of accessibility work; combobox and menus are hard to get right. |

Supporting libraries proposed (all bundled, CSP-safe): `lucide-react` (icons),
`sonner` (toasts), `@tanstack/react-virtual` (long lists), `cmdk` (palette),
`@fontsource-variable/inter` (font). No animation library at first: CSS transitions and
Tailwind keyframes cover the motion budget above.

---

## 4. Sources

- TanStack Query v5, Optimistic Updates: https://tanstack.com/query/v5/docs/framework/react/guides/optimistic-updates
- TanStack Virtual, Chat: https://tanstack.com/virtual/latest/docs/chat
- W3C, What's new in WCAG 2.2: https://w3.org/WAI/standards-guidelines/wcag/new-in-22/
- Nielsen Norman Group, Response Times: The 3 Important Limits: https://www.nngroup.com/alertbox/response-times.html
- Nielsen Norman Group, Skeleton Screens 101: https://nngroup.com/articles/skeleton-screens/
- Nielsen Norman Group, Confirmation Dialogs: https://www.nngroup.com/articles/confirmation-dialog/
- web.dev, Interaction to Next Paint: https://web.dev/articles/inp
- web.dev, prefers-reduced-motion: https://web.dev/articles/prefers-reduced-motion
- Atlassian Design System, Applying motion: https://atlassian.design/foundations/motion/applying-motion
- Linear, How we redesigned the Linear UI: https://linear.app/now/how-we-redesigned-the-linear-ui
- Intercom, How to use Command-K in the Inbox: https://www.intercom.com/help/en/articles/6272267-how-to-use-command-k-in-the-inbox
- Tailwind CSS v4, Theme variables: https://tailwindcss.com/docs/theme
- shadcn/ui, Base UI default (July 2026): https://ui.shadcn.com/docs/changelog/2026-07-base-ui-default
- cmdk: https://www.npmjs.com/package/cmdk
- Inter typeface: https://rsms.me/inter/

The NN/g skeleton-screens page could not be fetched while writing this; the guidance cited
from it is the widely quoted summary and should be re-checked against the page.

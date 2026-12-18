# Loading, feedback and forms roadmap: 3 phases

Status: Phases 1 and 2 are merged. Phase 3 is built (optimistic contact, field and team actions
with Undo toasts, confirms on risky "End"/"Stop" actions, and hover/focus prefetch through
`usePrefetch` in `src/lib/query/prefetch.ts`). Follows the UI revamp in [roadmap.md](roadmap.md), which is
merged. This plan is about how the app *behaves*: what people see while things load, what they
see when something goes wrong, and how forms guide them. The backend does not change unless a
step says "needs an API".

```
 Phase 1: Errors people understand   Phase 2: Forms that guide     Phase 3: Instant and safe
 friendly messages, toasts that  ──▶ inline errors at the right ──▶ more optimistic updates,
 stay, Retry/Undo, real-shaped       time, error summary, keep      undo, prefetch, confirm on
 skeletons, Retry on every screen    input, unsaved-change guard    risky actions, tests
```

Why this order: Phase 1 builds the shared pieces (error copy, toast actions, skeleton variants)
that Phases 2 and 3 reuse. Forms come second because their field errors need the error mapping
from Phase 1. Optimistic updates come last because each one needs an Undo toast and a rollback
test, which Phase 1 makes possible.

## What the research says

| Topic | Rule we adopt | Source |
| --- | --- | --- |
| Error wording | Say what happened and what to do next, in plain words. No codes, no blame. Be specific. Keep what the person typed. | [NN/g error message guidelines](https://www.nngroup.com/articles/error-message-guidelines/) |
| Where errors go | Put the message next to its cause. Match the place to how bad it is: inline for a field, toast for a background action, banner for a page, dialog only for severe. | [NN/g](https://www.nngroup.com/articles/error-message-guidelines/) |
| Toasts and accessibility | Errors should not vanish on a timer (WCAG 2.2.1). Avoid putting the only way to recover inside a toast that disappears. Give a way to dismiss. | [Adrian Roselli, Defining toast messages](https://adrianroselli.com/2020/01/defining-toast-messages.html), [Primer toasts](https://primer.style/accessibility/toasts/) |
| Validation timing | Check a field when the person leaves it, not while they type. Once an error shows, re-check on every keystroke and clear it the moment it is fixed. | [Baymard, inline form validation](https://baymard.com/blog/inline-form-validation) |
| Empty fields | "Reward early, punish late": don't flag an empty required field just because they tabbed past it. Flag it on submit. | [Smashing Magazine](https://smashingmagazine.com/2022/09/inline-validation-web-forms-ux/) |
| Submit button | Don't disable submit to signal "form incomplete"; it leaves people stuck. Disable only while sending. | [Smashing Magazine](https://smashingmagazine.com/2022/09/inline-validation-web-forms-ux/) |
| On submit | Show an error summary at the top, move focus to it, link each item to its field, and keep the person's answers. Use our own messages, not the browser's pop-ups (`noValidate`). | [GOV.UK validation pattern](https://design-system.service.gov.uk/patterns/validation/) |
| Loading | Under about 1 s show nothing extra. For a page or list, show a skeleton shaped like the real layout. For one small part waiting a few seconds, a spinner is fine. Over 10 s, show progress. | [NN/g skeleton screens](https://www.nngroup.com/articles/skeleton-screens/), [Carbon loading pattern](https://carbondesignsystem.com/patterns/loading-pattern/) |
| Optimistic updates | Cancel in-flight fetches, snapshot, update the cache, roll back and tell the person on error, refetch once settled. Pending items can also be shown from the mutation's own state. | [TanStack Query v5, optimistic updates](https://tanstack.com/query/v5/docs/framework/react/guides/optimistic-updates) |

## What the audit found

- **Error text is developer-shaped.** `errorMessage()` passes the server message through as is,
  so people see "Not Found", "Internal Server Error", "The request is not valid." or pydantic
  wording like "use 24-hour HH:MM". Only 429 and network failures get friendly text.
- **Field errors from the server are thrown away.** A 422 carries `details.errors` per field, but
  forms only show one `FormError` block at the bottom (49 of them). `TextField` and `SelectField`
  don't pass `error` to `Field`, and `SelectField` has no `hint`.
- **Error toasts disappear on a timer** and have no Retry, no Undo, and no reference id for
  support. There are no toast actions anywhere.
- **Browser pop-up validation.** 41 fields use HTML `required` and only one form has
  `noValidate`, so errors appear as browser bubbles in the browser's own wording.
- **No unsaved-changes guard.** Leaving a half-filled job, rule or settings form loses the work
  silently. `SaveBar` is used only on organization settings.
- **Generic loading.** The shared `Loading` (three grey lines) is used about 39 times, including
  tables, forms and detail pages, so the page jumps when data lands. Contacts list, users, home
  and the inbox already have proper skeletons.
- **Missing Retry on failure.** System status, contact fields, home, and the inbox conversation
  view, composer, timeline and list don't show `QueryError` with Retry.
- **Optimistic coverage is partial.** The shared helper is used for automation toggles and
  reorder, notifications, bulk tagging, org settings, and inbox status/assign. 58 mutations
  still wait for the server, several of them safe to make instant.
- **One risky action has no confirm.** Removing a phone number on contact detail runs straight
  away, with no busy state.
- **No prefetching.** Opening a contact, job, rule or conversation always starts cold.

## Phase 1: Errors people understand, and loading that fits

Goal: whenever something fails, the person knows what happened and what to do, without reading
a code. Every screen loads in a shape that matches what is coming.

1. **`friendlyError()` copy map** in `src/lib/api/error-message.ts`
   - Map by error `code` first, then HTTP status, then a safe default. Examples:
     - 401 → "You've been signed out. Sign in again to carry on."
     - 403 → "You don't have permission to do this. Ask an admin if you need it."
     - 404 → "This item no longer exists. It may have been deleted."
     - 409 → "Someone else changed this. We've loaded the latest version."
     - 413 / `CSV_*` → what's wrong with the file and how to fix it.
     - 422 → "Some details need fixing." plus field messages (Phase 2 places them).
     - 5xx → "Something went wrong on our side. Try again in a moment."
     - Network → "You seem to be offline. Check your connection and try again."
   - Known domain codes (`number_paused`, `template_not_approved`, `LastAdminError`,
     `TeamNameTakenError` and the rest) get their own plain sentence.
   - Rewrite the developer-style backend validation messages on the frontend side, by field.
   - Unit tests for every mapped code and status.
2. **Better error toasts** in `src/components/ui/toaster.tsx`
   - Title says what failed ("Couldn't save the rule"), body says what to do.
   - Error toasts stay until dismissed. Success toasts keep auto-dismiss.
   - Optional actions: **Retry** (re-runs the same mutation) and **Undo** (for optimistic changes).
     The same action is always available on the screen too, so the toast is never the only way.
   - "Copy reference" puts the request id on the clipboard for support, shown small, never as
     the main message.
   - One toast per failure: repeated identical errors collapse into one with a count.
3. **Loading variants** in `src/components/ui/page.tsx`
   - `Loading` gets shapes: `table`, `list`, `cards`, `form`, `detail`. Each mirrors the real
     layout so nothing jumps when data arrives.
   - A short delay (about 300 ms) before showing it, so fast loads don't flash a skeleton.
   - Replace the generic version on the ~35 screens listed in the audit.
4. **Retry everywhere** – add `QueryError` with Retry to system status, contact fields, home and
   the four inbox parts. Inbox errors stay inside their pane, not the whole page.
5. **Tests** – error map, toast actions (Retry calls the mutation again, Undo restores), skeleton
   variants render with `role="status"`, and axe checks on the toast.

Per screen: every screen gets the new error copy. Screens that change visibly: platform
operations, organizations and audit; automation executions, rules and editor; bulk runs, jobs and
editor; notifications; contacts duplicates, fields, detail and import; org, WhatsApp accounts,
audit log, support access and teams settings; system status; home; inbox.

Left alone: screens that already have a layout skeleton (contacts list, users, home stats, inbox
lists) keep theirs. Auth token checks keep a small spinner, since there is no layout to mirror.

## Phase 2: Forms that guide

Goal: people find out about a problem at the right moment, right next to the field, and never
lose what they typed.

1. **One validation behaviour for every form** (small `useFormValidation` helper)
   - `noValidate` on every `<form>`; replace HTML `required` with our own checks and messages.
   - Check on blur. Once a field shows an error, re-check on each keystroke and clear it as soon
     as it's valid. Empty required fields are only flagged on submit.
   - Ignore spaces, dashes and brackets in phone numbers before checking.
2. **Field-level errors**
   - `TextField` and `SelectField` pass `error` to `Field` (with `aria-invalid` and
     `aria-describedby`), and `SelectField` gains `hint`.
   - Server 422 `details.errors` are mapped to the matching field in plain words. Anything that
     doesn't match a field goes in the summary.
3. **Error summary on submit** – a box at the top listing each problem as a link to its field,
   focus moved to it, and the page title prefixed with "Error: ". The job and rule editors'
   existing `formProblems` / `stepProblems` feed the same summary.
4. **Submit button** – never disabled to mean "incomplete". Disabled with "Saving…" only while
   the request is in flight, so double submits can't happen.
5. **Keep input on error** – no form resets on failure. Values only clear after success where
   that makes sense (for example invite user).
6. **Unsaved-changes guard** – warn on tab close (`beforeunload`) and on in-app navigation when a
   form is dirty. Used on the bulk job editor, automation rule editor, contact detail, and all
   settings forms. `SaveBar` (sticky "You have unsaved changes · Discard · Save") is added to the
   longer settings forms.
7. **Help text** – short hints under fields people get wrong (phone format, time format, CSV
   columns, template variables), written in plain words.
8. **Contact detail forms** – bring this page onto the revamp components (sections, real
   checkboxes, field errors) since it's the last screen still on the old look.
9. **Tests** – timing rules (no error on first blur of an empty field, clears on fix), 422
   mapping, error summary focus, unsaved guard on navigation.

Per screen: auth (sign in, sign up, reset, accept invite), contacts (new, detail, fields, import
wizard), bulk job editor, automation rule editor, settings (organization, users invite, teams,
WhatsApp accounts, support access), platform operations forms.

Left alone: search boxes and filters, which don't validate. The inbox composer keeps its own
send flow (it already shows pending and failed messages).

## Phase 3: Instant and safe

Goal: common, easy-to-undo actions feel instant; risky ones stay deliberate.

1. **More optimistic updates** with the shared `useOptimisticMutation` helper, each with
   rollback, a clear error toast, and Undo where it fits:
   - Contact detail: tags (checkboxes stay clickable), opt-in, make primary, stop/allow bulk
     messages, archive/restore contact, detail edits.
   - Contact fields: archive/unarchive field.
   - Teams: rename.
   - Automation rules: rule edits where `version` allows a clean conflict rollback.
   - Bulk jobs: draft edits (not starting or cancelling runs).

   Built note: rule edits and bulk draft edits stayed non-optimistic. Both editors leave the page
   after Save, so an error that arrived after leaving would lose what was typed. They keep an
   honest pending Save and show errors in place.
2. **Undo toasts** – for archive, tag removal and similar reversible actions: "Contact
   archived · Undo".
3. **Confirm and busy on risky actions** – removing a phone number gets a confirm and a busy
   state. Check and fix support access "End", platform operations "End" and import cancel so
   each has a confirm and a pending state.
4. **Prefetch** – on hover or focus of a link to a contact, job, rule or conversation, prefetch
   its detail query, so opening it is instant. Keep `keepPreviousData` on paged lists.
5. **Tests** – a rollback test for every new optimistic action (cache restored, toast shown, Undo
   works), plus prefetch tests.

Never optimistic (unchanged from [roadmap.md](roadmap.md)): bulk run start/cancel, contact merge,
CSV import start, removing users, role and permission changes, MFA and security settings,
WhatsApp connect/disconnect, platform kill switches and DLQ replay. These keep a confirm step
and an honest pending state, because they can't be cleanly undone or affect other people.

## Rough size

| Phase | Main work | Suggested PRs |
| --- | --- | --- |
| 1 | Error copy map, toast actions, 5 skeleton shapes on ~35 screens, Retry on 7 screens | 2–3 |
| 2 | Validation helper, field errors, error summary, unsaved guard, contact detail forms | 3–4 |
| 3 | ~10 optimistic actions, undo toasts, 3–4 confirms, prefetch, rollback tests | 2–3 |

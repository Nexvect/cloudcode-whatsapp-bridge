"use client";

import { FileText, Paperclip, Send, StickyNote, X } from "lucide-react";
import {
  useId,
  useImperativeHandle,
  useRef,
  useState,
  useSyncExternalStore,
  type DragEvent,
  type FormEvent,
  type KeyboardEvent,
  type Ref,
} from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { QueryError } from "@/components/ui/query-error";
import { Switch } from "@/components/ui/switch";
import { notifyError } from "@/components/ui/toaster";
import {
  useReplyTemplates,
  type Conversation,
  type ConversationActions,
  type Template,
} from "@/features/inbox/api";
import {
  fillTemplate,
  formatFileSize,
  formatTime,
  templateBodyParameters,
} from "@/features/inbox/timeline";

export type ComposerMode = "reply" | "note";
export type ComposerHandle = { focus: (mode: ComposerMode) => void };

export function newKey() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;
}

/* "Enter sends" is a per-browser preference (on by default; off means ⌘/Ctrl+Enter sends). */
const ENTER_KEY = "cc-enter-sends";
const enterListeners = new Set<() => void>();
function readEnterSends() {
  try {
    return window.localStorage.getItem(ENTER_KEY) !== "off";
  } catch {
    return true;
  }
}
function useEnterSends(): [boolean, (on: boolean) => void] {
  const value = useSyncExternalStore(
    (listener) => {
      enterListeners.add(listener);
      return () => enterListeners.delete(listener);
    },
    readEnterSends,
    () => true,
  );
  const set = (on: boolean) => {
    try {
      window.localStorage.setItem(ENTER_KEY, on ? "on" : "off");
    } catch {
      // storage blocked: the choice lasts until reload
    }
    enterListeners.forEach((listener) => listener());
  };
  return [value, set];
}

/** True when this key press should submit, given the "Enter sends" preference. */
export function isSubmitKey(
  event: Pick<KeyboardEvent, "key" | "shiftKey" | "metaKey" | "ctrlKey" | "nativeEvent">,
  enterSends: boolean,
) {
  if (event.key !== "Enter" || event.nativeEvent.isComposing) return false;
  if (event.metaKey || event.ctrlKey) return true;
  return enterSends && !event.shiftKey;
}

const textareaClasses =
  "text-fg placeholder:text-fg-subtle block max-h-48 min-h-10 w-full resize-none bg-transparent px-3 py-2.5 text-sm outline-none field-sizing-content";

/**
 * Pinned to the bottom of the conversation: Reply and Note tabs in one box (like Intercom),
 * an auto-growing text area, a file button and drag-and-drop. Sends and notes show in the
 * timeline at once; the box clears straight away because a failed send keeps its text there.
 * When WhatsApp's 24-hour window is closed, Reply becomes a template picker with a preview.
 */
export function Composer({
  organizationId,
  conversation,
  actions,
  ref,
}: {
  organizationId: string;
  conversation: Conversation;
  actions: ConversationActions;
  ref?: Ref<ComposerHandle>;
}) {
  const [mode, setMode] = useState<ComposerMode>("reply");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [enterSends, setEnterSends] = useEnterSends();
  const replyRef = useRef<HTMLTextAreaElement>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const templateRef = useRef<HTMLInputElement>(null);
  const enterId = useId();

  useImperativeHandle(ref, () => ({
    focus(next) {
      setMode(next);
      // Wait for the tab's field to render before focusing it.
      requestAnimationFrame(() => {
        if (next === "note") noteRef.current?.focus();
        else (replyRef.current ?? templateRef.current)?.focus();
      });
    },
  }));

  function sendReply() {
    const trimmed = text.trim();
    if (!file && !trimmed) return;
    const key = newKey();
    if (file) {
      actions.send.mutate({
        key,
        content: { type: "media", media_id: "", caption: trimmed || undefined },
        file,
      });
    } else {
      actions.send.mutate({ key, content: { type: "text", text: trimmed } });
    }
    setText("");
    setFile(null);
    if (fileInput.current) fileInput.current.value = "";
  }

  function addNote() {
    const body = note.trim();
    if (!body) return;
    setNote("");
    actions.addNote.mutate(body, {
      // Put the words back so nothing typed is lost.
      onError: (error) => {
        setNote((current) => current || body);
        notifyError(error, "Couldn't save the note");
      },
    });
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (mode === "note") addNote();
    else sendReply();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (isSubmitKey(event, enterSends)) {
      event.preventDefault();
      if (mode === "note") addNote();
      else sendReply();
    }
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files?.[0];
    if (dropped && mode === "reply" && conversation.window_open) setFile(dropped);
  }

  const windowClosed = !conversation.window_open;

  return (
    <form
      onSubmit={onSubmit}
      onDragOver={(event) => {
        if (mode === "reply" && !windowClosed && event.dataTransfer.types.includes("Files")) {
          event.preventDefault();
          setDragging(true);
        }
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      aria-label="Write a reply or note"
      className="border-line bg-surface shrink-0 border-t px-3 pt-2 pb-3 sm:px-4"
    >
      <div role="tablist" aria-label="Write" className="mb-2 flex gap-1">
        {(
          [
            ["reply", "Reply"],
            ["note", "Note"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={mode === value}
            onClick={() => setMode(value)}
            className={cn(
              "h-7 rounded-md px-2.5 text-xs font-medium transition-colors",
              mode === value
                ? value === "note"
                  ? "bg-warning-subtle text-warning-fg"
                  : "bg-muted text-fg"
                : "text-fg-muted hover:text-fg",
            )}
          >
            {label}
          </button>
        ))}
        {mode === "reply" && conversation.window_open ? (
          <span className="text-fg-subtle ml-auto self-center text-xs">
            Window closes {formatTime(conversation.window_expires_at)}
          </span>
        ) : null}
      </div>

      {mode === "note" ? (
        <div className="border-warning-line bg-warning-subtle focus-within:ring-ring rounded-xl border focus-within:ring-2">
          <textarea
            ref={noteRef}
            aria-label="Internal note"
            maxLength={10000}
            rows={1}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Only your team sees notes"
            className={textareaClasses}
          />
          <div className="flex items-center gap-2 px-2 pb-2">
            <span className="text-warning-fg inline-flex items-center gap-1 text-xs">
              <StickyNote aria-hidden="true" className="size-3.5" />
              Never sent to the customer
            </span>
            <Button
              type="submit"
              size="sm"
              variant="secondary"
              className="ml-auto"
              disabled={!note.trim()}
            >
              Add note
            </Button>
          </div>
        </div>
      ) : windowClosed ? (
        <TemplateComposer
          organizationId={organizationId}
          actions={actions}
          inputRef={templateRef}
        />
      ) : (
        <div
          className={cn(
            "border-line-strong bg-surface focus-within:ring-ring rounded-xl border focus-within:ring-2",
            dragging && "border-accent bg-subtle",
          )}
        >
          {file ? (
            <div className="px-2 pt-2">
              <span className="bg-muted inline-flex max-w-full items-center gap-2 rounded-lg py-1 pr-1 pl-2 text-xs">
                <FileText aria-hidden="true" className="text-fg-muted size-3.5 shrink-0" />
                <span className="truncate font-medium">{file.name}</span>
                <span className="text-fg-muted shrink-0">{formatFileSize(file.size)}</span>
                <button
                  type="button"
                  aria-label={`Remove ${file.name}`}
                  onClick={() => {
                    setFile(null);
                    if (fileInput.current) fileInput.current.value = "";
                  }}
                  className="hover:bg-line flex size-5 items-center justify-center rounded"
                >
                  <X aria-hidden="true" className="size-3" />
                </button>
              </span>
            </div>
          ) : null}
          <textarea
            id="reply"
            ref={replyRef}
            aria-label="Reply"
            maxLength={4096}
            rows={1}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder={
              dragging
                ? "Drop the file to attach it"
                : file
                  ? "Add a caption (optional)"
                  : "Write a reply"
            }
            className={textareaClasses}
          />
          <div className="flex items-center gap-2 px-2 pb-2">
            <input
              ref={fileInput}
              type="file"
              aria-label="Attach a file"
              className="sr-only"
              tabIndex={-1}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
            <Button
              size="icon-sm"
              variant="ghost"
              aria-label="Attach a file"
              onClick={() => fileInput.current?.click()}
            >
              <Paperclip aria-hidden="true" />
            </Button>
            <label
              htmlFor={enterId}
              className="text-fg-muted ml-auto flex items-center gap-1.5 text-xs"
            >
              <Switch id={enterId} checked={enterSends} onCheckedChange={setEnterSends} />
              Enter sends
            </label>
            <Button type="submit" size="sm" disabled={!text.trim() && !file}>
              <Send aria-hidden="true" />
              Send
            </Button>
          </div>
        </div>
      )}
    </form>
  );
}

/* ── Template picker (window closed) ────────────────────────────────────────────────── */

/** Filter templates by name or language; every word must match. Exported for tests. */
export function filterTemplates(templates: readonly Template[], query: string): Template[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return templates.filter((template) => {
    const haystack = `${template.name} ${template.language}`.toLowerCase();
    return words.every((word) => haystack.includes(word));
  });
}

function TemplateComposer({
  organizationId,
  actions,
  inputRef,
}: {
  organizationId: string;
  actions: ConversationActions;
  inputRef: Ref<HTMLInputElement>;
}) {
  const templates = useReplyTemplates(organizationId);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [template, setTemplate] = useState<Template | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const listId = useId();
  const parameters = template ? templateBodyParameters(template) : [];
  const results = filterTemplates(templates.data ?? [], query);
  const highlighted = results[Math.min(active, results.length - 1)];

  function choose(next: Template) {
    setTemplate(next);
    setValues({});
    setQuery(`${next.name} (${next.language})`);
    setOpen(false);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((index) => (results.length ? (index + 1) % results.length : 0));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => (results.length ? (index - 1 + results.length) % results.length : 0));
    } else if (event.key === "Enter" && open && highlighted) {
      event.preventDefault();
      choose(highlighted);
    } else if (event.key === "Escape") {
      setOpen(false);
    }
  }

  function onSubmit() {
    if (!template) return;
    actions.send.mutate({
      key: newKey(),
      content: {
        type: "template",
        template_id: template.id,
        body_parameters: parameters.map((name) => values[name] ?? ""),
      },
    });
    setTemplate(null);
    setValues({});
    setQuery("");
  }

  const ready = template !== null && parameters.every((name) => values[name]?.trim());

  return (
    <div className="space-y-3">
      <p className="bg-warning-subtle text-warning-fg border-warning-line rounded-lg border px-3 py-2 text-sm">
        The 24-hour window is closed. WhatsApp only allows an approved template until the customer
        writes again.
      </p>
      {templates.isError ? (
        <QueryError query={templates} what="templates" />
      ) : (
        <div className="relative">
          <input
            ref={inputRef}
            role="combobox"
            aria-label="Template"
            aria-expanded={open}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={open && highlighted ? `${listId}-${highlighted.id}` : undefined}
            autoComplete="off"
            placeholder="Search approved templates"
            value={query}
            onFocus={() => setOpen(true)}
            onBlur={() => setOpen(false)}
            onChange={(event) => {
              setQuery(event.target.value);
              setTemplate(null);
              setOpen(true);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
            className="border-line-strong bg-surface text-fg focus:ring-ring h-9 w-full rounded-lg border px-3 text-sm outline-none focus:ring-2"
          />
          {open ? (
            <ul
              id={listId}
              role="listbox"
              aria-label="Templates"
              className="border-line bg-surface-raised absolute bottom-full z-20 mb-1 max-h-60 w-full overflow-y-auto rounded-lg border p-1 shadow-md"
            >
              {results.length === 0 ? (
                <li role="presentation" className="text-fg-muted px-2 py-3 text-center text-sm">
                  {templates.isPending ? "Loading templates…" : "No approved template matches."}
                </li>
              ) : (
                results.map((item, index) => (
                  <li
                    key={item.id}
                    id={`${listId}-${item.id}`}
                    role="option"
                    aria-selected={item.id === highlighted?.id}
                    // mousedown, so the input's blur does not close the list before the click
                    onMouseDown={(event) => {
                      event.preventDefault();
                      choose(item);
                    }}
                    onMouseMove={() => setActive(index)}
                    className={cn(
                      "cursor-default rounded-md px-2 py-1.5 text-sm",
                      item.id === highlighted?.id ? "bg-muted text-fg" : "text-fg-secondary",
                    )}
                  >
                    {item.name} <span className="text-fg-muted">({item.language})</span>
                  </li>
                ))
              )}
            </ul>
          ) : null}
        </div>
      )}

      {template ? (
        <>
          {parameters.map((name) => (
            <div key={name}>
              <label
                htmlFor={`param-${name}`}
                className="text-fg-secondary block text-xs font-medium"
              >
                {`Value for {{${name}}}`}
              </label>
              <input
                id={`param-${name}`}
                required
                maxLength={1024}
                value={values[name] ?? ""}
                onChange={(event) => setValues({ ...values, [name]: event.target.value })}
                className="border-line-strong bg-surface focus:ring-ring mt-1 h-9 w-full rounded-lg border px-3 text-sm outline-none focus:ring-2"
              />
            </div>
          ))}
          <figure className="bg-whatsapp-subtle rounded-xl px-3 py-2 text-sm">
            <figcaption className="text-fg-muted mb-0.5 text-xs">Preview</figcaption>
            <p className="whitespace-pre-wrap">{fillTemplate(template, values)}</p>
          </figure>
        </>
      ) : null}

      <div className="flex justify-end">
        <Button size="sm" disabled={!ready} onClick={onSubmit}>
          <Send aria-hidden="true" />
          Send template
        </Button>
      </div>
    </div>
  );
}

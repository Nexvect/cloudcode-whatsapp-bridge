import { CheckCheck, MessageCircle, Send, StickyNote } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/components/ui/cn";

/**
 * The left half of the sign-in pages. It is drawn from the product's own parts (an inbox row,
 * a shared conversation, a bulk send) rather than a photo, so it always matches the app, follows
 * light and dark through the design tokens, and stays sharp at any size. It is decorative: the
 * whole picture is hidden from screen readers, and the words underneath say the same thing.
 * It only shows from the `lg` breakpoint up; phones get the form alone.
 */
export function AuthShowcase() {
  return (
    <aside className="bg-subtle border-line-subtle relative hidden min-h-screen overflow-hidden border-r lg:flex lg:flex-col">
      {/* A fine grid that fades out towards the edges. */}
      <div
        aria-hidden="true"
        className="text-line absolute inset-0 [mask-image:radial-gradient(ellipse_70%_60%_at_50%_45%,black,transparent)]"
        style={{
          backgroundImage:
            "linear-gradient(to right, currentColor 1px, transparent 1px), linear-gradient(to bottom, currentColor 1px, transparent 1px)",
          backgroundSize: "32px 32px",
        }}
      />
      {/* One soft WhatsApp-green light behind the picture. */}
      <div
        aria-hidden="true"
        className="bg-whatsapp absolute top-[30%] left-1/2 size-[28rem] -translate-x-1/2 rounded-full opacity-[0.07] blur-3xl dark:opacity-[0.1]"
      />

      <div className="relative flex items-center gap-2.5 p-10">
        <span className="bg-accent text-on-accent flex size-8 items-center justify-center rounded-lg shadow-xs">
          <MessageCircle aria-hidden="true" className="size-4" />
        </span>
        <span className="text-fg text-lg font-semibold tracking-tight">CloudCode</span>
      </div>

      <div aria-hidden="true" className="relative flex flex-1 items-center justify-center px-10">
        <Scene />
      </div>

      <div className="relative max-w-md p-10 pt-6">
        <p className="text-fg text-2xl leading-tight font-semibold tracking-tight text-balance">
          Every WhatsApp chat, shared by your whole team.
        </p>
        <p className="text-fg-muted mt-3 text-sm leading-relaxed text-pretty">
          Assign conversations, reply together with notes on the side, and send updates to thousands
          of customers from one number.
        </p>
      </div>
    </aside>
  );
}

function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div className={cn("border-line bg-surface rounded-xl border shadow-lg", className)}>
      {children}
    </div>
  );
}

function Avatar({ initials, className }: { initials: string; className?: string }) {
  return (
    <span
      className={cn(
        "bg-muted text-fg-secondary flex size-7 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold",
        className,
      )}
    >
      {initials}
    </span>
  );
}

/** Staggered rise-in; people who ask for less motion get the picture straight away. */
function rise(delay: string) {
  return cn("motion-safe:animate-[auth-rise_700ms_var(--ease-enter)_both]", delay);
}

function Scene() {
  return (
    <div className="relative w-full max-w-[30rem] pt-6 pb-20">
      {/* Inbox list, peeking out behind the conversation. */}
      <Card
        className={cn(
          "absolute top-0 -left-6 w-56 -rotate-3 p-2 opacity-90",
          rise("[animation-delay:60ms]"),
        )}
      >
        <p className="text-fg-subtle px-2 pt-1 pb-2 text-[10px] font-medium tracking-wide uppercase">
          Inbox · Mine
        </p>
        {[
          { name: "Bilal Ahmed", text: "Order 4471 arrived, thanks", unread: false },
          { name: "Ayesha Malik", text: "Is the 2 kg pack back?", unread: true },
          { name: "Usman Tariq", text: "Can I change the address?", unread: true },
        ].map((row) => (
          <div
            key={row.name}
            className={cn(
              "flex items-center gap-2 rounded-lg px-2 py-1.5",
              row.name === "Ayesha Malik" && "bg-muted",
            )}
          >
            <Avatar initials={initialsOf(row.name)} className="size-6" />
            <div className="min-w-0 flex-1">
              <p className="text-fg truncate text-[11px] font-medium">{row.name}</p>
              <p className="text-fg-muted truncate text-[10px]">{row.text}</p>
            </div>
            {row.unread ? <span className="bg-whatsapp size-1.5 rounded-full" /> : null}
          </div>
        ))}
      </Card>

      {/* The shared conversation. */}
      <Card className={cn("relative ml-auto w-[22rem]", rise("[animation-delay:160ms]"))}>
        <div className="border-line-subtle flex items-center gap-2.5 border-b px-4 py-3">
          <Avatar initials="AM" />
          <div className="min-w-0 flex-1">
            <p className="text-fg text-xs font-semibold">Ayesha Malik</p>
            <p className="text-fg-muted text-[10px]">Customer since March · Lahore</p>
          </div>
          <span className="border-line text-fg-secondary rounded-full border px-2 py-0.5 text-[10px]">
            VIP
          </span>
        </div>

        <div className="space-y-2.5 px-4 py-4">
          <Bubble side="in">Hi, is the 2 kg pack back in stock?</Bubble>
          <Bubble side="out" meta="Sara · 10:42">
            Yes, it came in this morning. Shall I keep one aside for you?
          </Bubble>
          <Bubble side="in">Please do, I&apos;ll pick it up at 5.</Bubble>
          <div className="border-note-line bg-note-subtle text-note-fg flex items-start gap-1.5 rounded-lg border border-dashed px-2.5 py-1.5 text-[10px]">
            <StickyNote className="mt-px size-3 shrink-0" />
            <span>
              <span className="font-semibold">Note from Sara:</span> one 2 kg pack on hold, shelf B.
            </span>
          </div>
        </div>

        <div className="border-line-subtle flex items-center gap-2 border-t px-3 py-2.5">
          <span className="bg-subtle text-fg-subtle flex-1 rounded-lg px-3 py-1.5 text-[10px]">
            Reply on WhatsApp…
          </span>
          <span className="bg-whatsapp text-on-whatsapp flex size-7 items-center justify-center rounded-lg">
            <Send className="size-3.5" />
          </span>
        </div>
      </Card>

      {/* Who has it. */}
      <Card
        className={cn(
          "absolute top-2 -right-4 flex items-center gap-2 rounded-full py-1 pr-3 pl-1",
          rise("[animation-delay:320ms]"),
        )}
      >
        <Avatar initials="SK" className="bg-whatsapp-subtle text-fg size-6" />
        <span className="text-fg text-[11px] font-medium">Assigned to Sara</span>
      </Card>

      {/* A bulk send going out. */}
      <Card
        className={cn(
          "absolute -bottom-3 -left-6 w-60 rotate-[1.5deg] p-3.5",
          rise("[animation-delay:440ms]"),
        )}
      >
        <div className="flex items-center justify-between">
          <p className="text-fg text-[11px] font-semibold">Eid offer · bulk send</p>
          <span className="text-success-fg text-[10px] font-medium">Sending</span>
        </div>
        <div className="bg-muted mt-2.5 h-1.5 overflow-hidden rounded-full">
          <div className="bg-whatsapp h-full w-[95%] rounded-full" />
        </div>
        <p className="text-fg-muted mt-2 text-[10px]">
          <span className="text-fg font-medium tabular-nums">1,180</span> of 1,240 delivered
        </p>
      </Card>
    </div>
  );
}

function Bubble({
  side,
  meta,
  children,
}: {
  side: "in" | "out";
  meta?: string;
  children: ReactNode;
}) {
  if (side === "in") {
    return (
      <div className="bg-muted text-fg max-w-[80%] rounded-2xl rounded-tl-md px-3 py-2 text-[11px] leading-snug">
        {children}
      </div>
    );
  }
  return (
    <div className="ml-auto max-w-[80%]">
      <div className="bg-whatsapp-subtle text-fg rounded-2xl rounded-tr-md px-3 py-2 text-[11px] leading-snug">
        {children}
      </div>
      {meta ? (
        <p className="text-fg-subtle mt-1 flex items-center justify-end gap-1 text-[9px]">
          {meta}
          <CheckCheck className="text-info size-3" />
        </p>
      ) : null}
    </div>
  );
}

function initialsOf(name: string): string {
  return name
    .split(" ")
    .map((part) => part[0])
    .join("");
}

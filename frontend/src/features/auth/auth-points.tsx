import { Bell, History, KeyRound, MessagesSquare, StickyNote, UsersRound } from "lucide-react";
import type { LucideIcon } from "lucide-react";

type Point = { icon: LucideIcon; title: string; text: string };

function PointList({ heading, points }: { heading: string; points: Point[] }) {
  return (
    <section aria-label={heading} className="border-line-subtle space-y-4 border-t pt-6">
      <p className="text-fg-subtle text-xs font-medium tracking-wide uppercase">{heading}</p>
      <ul className="space-y-3.5">
        {points.map(({ icon: Icon, title, text }) => (
          <li key={title} className="flex gap-3">
            <span className="border-line bg-surface text-fg-secondary flex size-8 shrink-0 items-center justify-center rounded-lg border shadow-xs">
              <Icon aria-hidden="true" className="size-4" />
            </span>
            <span className="min-w-0">
              <span className="text-fg block text-sm font-medium">{title}</span>
              <span className="text-fg-muted block text-[0.8125rem] leading-snug">{text}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Under the sign-in form: what keeps the account safe. */
export function SignInPoints() {
  return (
    <PointList
      heading="Built for teams"
      points={[
        {
          icon: KeyRound,
          title: "Two-step sign-in",
          text: "Turn on an authenticator code for your account.",
        },
        {
          icon: UsersRound,
          title: "Roles and permissions",
          text: "Everyone sees only what their role allows.",
        },
        {
          icon: History,
          title: "Audit log",
          text: "Admins can see who changed what, and when.",
        },
      ]}
    />
  );
}

/** Under the invitation form: what joining gets you. */
export function JoinPoints() {
  return (
    <PointList
      heading="What you can do once you're in"
      points={[
        {
          icon: MessagesSquare,
          title: "Reply from your team's number",
          text: "Customers keep one WhatsApp chat, whoever answers.",
        },
        {
          icon: StickyNote,
          title: "Leave notes for your team",
          text: "Notes sit beside the chat and customers never see them.",
        },
        {
          icon: Bell,
          title: "Know when a chat is yours",
          text: "You get told when a conversation is assigned to you.",
        },
      ]}
    />
  );
}

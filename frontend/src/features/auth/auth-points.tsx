type Point = { title: string; text: string };

function PointList({ heading, points }: { heading: string; points: Point[] }) {
  return (
    <section aria-label={heading} className="border-line-subtle space-y-4 border-t pt-6">
      <p className="text-fg-secondary text-sm font-medium">{heading}</p>
      <ul className="space-y-3">
        {points.map(({ title, text }) => (
          <li key={title}>
            <span className="text-fg block text-sm font-medium">{title}</span>
            <span className="text-fg-muted block text-[0.8125rem] leading-snug">{text}</span>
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
        { title: "Two-step sign-in", text: "Turn on an authenticator code for your account." },
        { title: "Roles and permissions", text: "Everyone sees only what their role allows." },
        { title: "Audit log", text: "Admins can see who changed what, and when." },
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
          title: "Reply from your team's number",
          text: "Customers keep one WhatsApp chat, whoever answers.",
        },
        {
          title: "Leave notes for your team",
          text: "Notes sit beside the chat and customers never see them.",
        },
        {
          title: "Know when a chat is yours",
          text: "You get told when a conversation is assigned to you.",
        },
      ]}
    />
  );
}

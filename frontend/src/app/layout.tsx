import type { Metadata, Viewport } from "next";

import { Providers } from "@/app/providers";
import { THEME_INIT_SCRIPT } from "@/lib/theme/init-script";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "CloudCode WhatsApp Bridge", template: "%s · CloudCode" },
  description: "WhatsApp Inbox and Bulk Messaging for your business",
  robots: { index: false, follow: false }, // a private dashboard: keep it out of search engines
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#141518" },
  ],
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // The inline script sets the theme class before the first paint, so a dark-mode visitor
    // never sees a white flash. It changes <html> before React hydrates, hence the warning opt-out.
    <html lang="en" className="h-full antialiased" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="bg-canvas text-fg flex min-h-full flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}

import type { Metadata } from "next";

import { Providers } from "@/app/providers";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "CloudCode WhatsApp Bridge", template: "%s · CloudCode" },
  description: "WhatsApp Inbox and Bulk Messaging for your business",
  robots: { index: false, follow: false }, // a private dashboard: keep it out of search engines
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}

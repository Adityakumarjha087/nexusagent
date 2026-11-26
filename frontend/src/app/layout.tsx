import type { Metadata, Viewport } from "next";

import { Providers } from "@/components/app/providers";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "NexusAgent", template: "%s · NexusAgent" },
  description: "Multi-agent autonomous research assistant: plan, search, read, critique and write cited reports.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
  ],
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-background font-sans text-foreground antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}

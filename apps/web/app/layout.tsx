import type { Metadata, Viewport } from "next";

import { Disclaimer } from "@/components/disclaimer";
import { SiteNav } from "@/components/site-nav";
import { ThemeProvider } from "@/components/theme-provider";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Purple Setup Scanner",
    template: "%s · Purple Setup Scanner",
  },
  description:
    "Rule-based scanner for the bearish purple setup on NSE daily candles. Decision support only — it never places orders.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-background">
        <ThemeProvider
          attribute="class"
          defaultTheme="dark"
          enableSystem
          disableTransitionOnChange
        >
          <a href="#main-content" className="skip-link">
            Skip to main content
          </a>

          <div className="flex min-h-screen flex-col lg:flex-row">
            <SiteNav />

            <div className="flex min-w-0 flex-1 flex-col">
              <main
                id="main-content"
                className="flex-1 px-4 py-4 sm:px-5 lg:px-6 lg:py-5 xl:px-8"
              >
                {children}
              </main>

              <footer className="border-t border-border/70">
                <div className="mx-auto max-w-[100rem] space-y-2 px-4 py-3 sm:px-5 lg:px-6 xl:px-8">
                  <Disclaimer variant="inline" />
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[0.6875rem] text-muted-foreground">
                    <p>Purple Scanner · NSE operations</p>
                    <p>All times in IST (Asia/Kolkata)</p>
                  </div>
                </div>
              </footer>
            </div>
          </div>
        </ThemeProvider>
      </body>
    </html>
  );
}

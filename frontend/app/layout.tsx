import type { Metadata } from "next";
import "./globals.css";

import { Providers } from "@/components/app/providers";

export const metadata: Metadata = {
  title: "Binder Machine",
  description: "AI prep workbench for small CPA firms",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}

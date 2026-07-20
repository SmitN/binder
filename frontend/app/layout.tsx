import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Binder Machine",
  description: "AI prep workbench for small CPA firms",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

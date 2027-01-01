import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bumble Q’s Brain",
  description: "See what Bumble Q, your talking robot pet, sees",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Fetchly — All Your Media. One Place.",
  description:
    "A simple, responsible toolkit for working with media you own or are authorized to use.",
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

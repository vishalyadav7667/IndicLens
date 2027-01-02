import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  applicationName: "IndicLens",
  title: "IndicLens — Multilingual Document OCR & Translator",
  description:
    "Indian Language Document Intelligence using local OCR and BHASHINI language technology.",
  icons: {
    icon: [
      { url: "/icon.svg", type: "image/svg+xml" },
      { url: "/favicon.ico", sizes: "any" },
    ],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col bg-slate-50 text-slate-900 font-sans">
        {children}
      </body>
    </html>
  );
}

import type { Metadata } from "next";
import { Instrument_Sans, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const instrumentSans = Instrument_Sans({
  variable: "--font-instrument-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

// Commit Mono is not on Google Fonts; JetBrains Mono is the fallback the spec
// names. Mono is a first-class role here, not a code-block afterthought —
// numerals, SQL, table cells and metric names all use it.
const commitMono = JetBrains_Mono({
  variable: "--font-commit-mono",
  subsets: ["latin"],
  weight: ["400", "500"],
});

export const metadata: Metadata = {
  title: "Clara — conversational analytics you can check",
  description:
    "Ask a business question in plain English. Get a verified number, the SQL behind it, and an honest confidence signal — or an honest refusal.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${instrumentSans.variable} ${commitMono.variable} antialiased`}>
        {children}
      </body>
    </html>
  );
}

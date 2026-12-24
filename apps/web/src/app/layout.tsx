import type { Metadata } from "next";
import Link from "next/link";
import { Navbar } from "@/components/Navbar";

import "./globals.css";

export const metadata: Metadata = {
  title: "OpportunityOS — Verified Global Opportunities",
  description:
    "Discover verified hackathons, scholarships, internships, fellowships, grants, research programs, and more across 15 categories.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
        <Navbar />
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6">{children}</main>
        <footer className="border-t border-slate-200 bg-white py-6 text-xs text-slate-500">
          <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-3 px-4 sm:flex-row sm:px-6">
            <p>
              OpportunityOS · Public listings strictly require verification and preserve original
              source attribution.
            </p>
            <div className="flex items-center gap-4">
              <Link href="/" className="hover:text-slate-800">
                Discover
              </Link>
              <Link href="/categories" className="hover:text-slate-800">
                Categories
              </Link>
              <Link href="/saved" className="hover:text-slate-800">
                Saved
              </Link>
              <Link href="/applications" className="hover:text-slate-800">
                Applications
              </Link>
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}

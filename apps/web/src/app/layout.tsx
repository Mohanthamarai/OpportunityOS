import type { Metadata } from "next";
import Link from "next/link";
import { NextIntlClientProvider } from "next-intl";
import { getLocale, getMessages, getTranslations } from "next-intl/server";

import { Navbar } from "@/components/Navbar";
import { isRtlLocale } from "@/i18n/config";

import "./globals.css";

export const metadata: Metadata = {
  title: "OpportunityOS — Verified Global Opportunities",
  description:
    "Discover verified hackathons, scholarships, internships, fellowships, grants, research programs, and more across 15 categories.",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const locale = await getLocale();
  const messages = await getMessages();
  const t = await getTranslations("app");
  const tNav = await getTranslations("nav");
  const dir = isRtlLocale(locale) ? "rtl" : "ltr";

  return (
    <html lang={locale} dir={dir}>
      <body className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
        <NextIntlClientProvider locale={locale} messages={messages}>
          <Navbar />
          <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6">{children}</main>
          <footer className="border-t border-slate-200 bg-white py-6 text-xs text-slate-500">
            <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-3 px-4 sm:flex-row sm:px-6">
              <p>{t("footerNotice")}</p>
              <div className="flex items-center gap-4">
                <Link href="/" className="hover:text-slate-800">
                  {tNav("discover")}
                </Link>
                <Link href="/categories" className="hover:text-slate-800">
                  {tNav("categories")}
                </Link>
                <Link href="/saved" className="hover:text-slate-800">
                  {tNav("saved")}
                </Link>
                <Link href="/applications" className="hover:text-slate-800">
                  {tNav("applications")}
                </Link>
              </div>
            </div>
          </footer>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";
import {
  Bell,
  Bookmark,
  Calendar,
  Compass,
  ClipboardList,
  LayoutGrid,
  Menu,
  PlusCircle,
  ShieldCheck,
  User,
  X,
} from "lucide-react";

const NAV_ITEMS = [
  { href: "/", key: "discover", icon: Compass, fallback: "Discover" },
  { href: "/categories", key: "categories", icon: LayoutGrid, fallback: "Categories" },
  { href: "/saved", key: "saved", icon: Bookmark, fallback: "Saved" },
  { href: "/applications", key: "applications", icon: ClipboardList, fallback: "My Applications" },
  { href: "/calendar", key: "calendar", icon: Calendar, fallback: "Calendar" },
  { href: "/notifications", key: "notifications", icon: Bell, fallback: "Notifications" },
  { href: "/submit", key: "submit", icon: PlusCircle, fallback: "Submit" },
  { href: "/profile", key: "profile", icon: User, fallback: "Profile" },
] as const;

export function Navbar() {
  const pathname = usePathname();
  const t = useTranslations("nav");
  const [mobileOpen, setMobileOpen] = useState(false);

  const isActive = (href: string) => {
    if (href === "/") return pathname === "/";
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6">
        <Link
          href="/"
          className="flex shrink-0 items-center gap-2 font-semibold tracking-tight text-slate-900"
          aria-label={t("homeAria")}
        >
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white">
            <Compass className="h-4 w-4" aria-hidden="true" />
          </span>
          <span>OpportunityOS</span>
        </Link>

        {/* Desktop & Tablet Navigation */}
        <nav aria-label={t("primaryNavAria")} className="hidden items-center gap-1 lg:flex">
          {NAV_ITEMS.map(({ href, key, icon: Icon, fallback }) => {
            const active = isActive(href);
            const label = key === "submit" ? fallback : t(key);
            return (
              <Link
                key={href}
                href={href}
                className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-brand-50 text-brand-700"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
                aria-current={active ? "page" : undefined}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          <span className="hidden items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 xl:inline-flex">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            {t("verifiedOnly")}
          </span>

          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            className="inline-flex items-center justify-center rounded-lg border border-slate-200 p-2 text-slate-700 hover:bg-slate-100 lg:hidden"
            aria-label={mobileOpen ? t("closeMenu") : t("openMenu")}
            aria-expanded={mobileOpen}
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {/* Mobile / Small Tablet Drawer */}
      {mobileOpen ? (
        <nav
          aria-label={t("mobileNavAria")}
          className="border-t border-slate-200 bg-white px-4 pb-4 pt-2 lg:hidden"
        >
          <div className="grid gap-1 sm:grid-cols-2">
            {NAV_ITEMS.map(({ href, key, icon: Icon, fallback }) => {
              const active = isActive(href);
              const label = key === "submit" ? fallback : t(key);
              return (
                <Link
                  key={href}
                  href={href}
                  onClick={() => setMobileOpen(false)}
                  className={`flex items-center gap-2 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                    active
                      ? "bg-brand-50 text-brand-700"
                      : "text-slate-700 hover:bg-slate-100"
                  }`}
                  aria-current={active ? "page" : undefined}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{label}</span>
                </Link>
              );
            })}
          </div>
        </nav>
      ) : null}
    </header>
  );
}

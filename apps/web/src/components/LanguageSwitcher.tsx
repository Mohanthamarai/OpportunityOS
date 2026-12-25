"use client";

import { Globe } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useTransition } from "react";

import {
  SUPPORTED_UI_LOCALES,
  UI_LOCALE_COOKIE,
  UI_LOCALE_LABELS,
  isSupportedUiLocale,
} from "@/i18n/config";

export function LanguageSwitcher() {
  const locale = useLocale();
  const router = useRouter();
  const t = useTranslations("nav");
  const [isPending, startTransition] = useTransition();

  function handleChange(nextValue: string) {
    if (!isSupportedUiLocale(nextValue) || nextValue === locale) {
      return;
    }
    const maxAgeSeconds = 60 * 60 * 24 * 365;
    document.cookie = `${UI_LOCALE_COOKIE}=${encodeURIComponent(nextValue)}; Path=/; Max-Age=${maxAgeSeconds}; SameSite=Lax`;
    startTransition(() => {
      // Refresh server components with the new cookie locale without changing the URL
      // or forcing a full browser reload.
      router.refresh();
    });
  }

  return (
    <label className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50">
      <Globe className="h-3.5 w-3.5 shrink-0 text-slate-500" aria-hidden="true" />
      <span className="sr-only">{t("languageLabel")}</span>
      <select
        value={isSupportedUiLocale(locale) ? locale : "en"}
        onChange={(e) => handleChange(e.target.value)}
        disabled={isPending}
        aria-label={t("languageLabel")}
        className="cursor-pointer bg-transparent pr-1 text-xs font-medium text-slate-800 focus:outline-none disabled:opacity-60"
      >
        {SUPPORTED_UI_LOCALES.map((code) => (
          <option key={code} value={code}>
            {UI_LOCALE_LABELS[code]}
          </option>
        ))}
      </select>
    </label>
  );
}

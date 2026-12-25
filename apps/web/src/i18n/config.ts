export const SUPPORTED_UI_LOCALES = ["en"] as const;
export type SupportedUiLocale = (typeof SUPPORTED_UI_LOCALES)[number];

export const DEFAULT_UI_LOCALE: SupportedUiLocale = "en";
export const UI_LOCALE_COOKIE = "opportunityos_locale";

export const UI_LOCALE_LABELS: Record<SupportedUiLocale, string> = {
  en: "English",
};

const RTL_PREFIXES = new Set(["ar", "he", "fa", "ur"]);

export function isSupportedUiLocale(value: string | null | undefined): value is SupportedUiLocale {
  return value === "en";
}

export function isRtlLocale(locale: string | null | undefined): boolean {
  if (!locale) return false;
  const base = locale.trim().toLowerCase().split("-")[0];
  return RTL_PREFIXES.has(base);
}

/** English-only UI: always resolves to `en`. Multilingual opportunity data is preserved separately. */
export function resolveAcceptLanguage(_header: string | null | undefined): SupportedUiLocale {
  return DEFAULT_UI_LOCALE;
}

export function resolveUiLocale(_candidate: string | null | undefined): SupportedUiLocale {
  return DEFAULT_UI_LOCALE;
}

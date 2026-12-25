export const SUPPORTED_UI_LOCALES = ["en"] as const;
export type SupportedUiLocale = (typeof SUPPORTED_UI_LOCALES)[number];

export const DEFAULT_UI_LOCALE: SupportedUiLocale = "en";
export const UI_LOCALE_COOKIE = "opportunityos_locale";

const RTL_PREFIXES = new Set(["ar", "he", "fa", "ur"]);

export function isRtlLocale(locale: string | null | undefined): boolean {
  if (!locale) return false;
  const base = locale.trim().toLowerCase().split("-")[0];
  return RTL_PREFIXES.has(base);
}

export function resolveUiLocale(candidate: string | null | undefined): SupportedUiLocale {
  if (!candidate) return DEFAULT_UI_LOCALE;
  const normalized = candidate.trim().toLowerCase().split(",")[0]?.split(";")[0]?.trim() ?? "";
  const base = normalized.split("-")[0] ?? "";
  if ((SUPPORTED_UI_LOCALES as readonly string[]).includes(normalized)) {
    return normalized as SupportedUiLocale;
  }
  if ((SUPPORTED_UI_LOCALES as readonly string[]).includes(base)) {
    return base as SupportedUiLocale;
  }
  return DEFAULT_UI_LOCALE;
}

export const SUPPORTED_UI_LOCALES = ["en", "ta-IN", "hi-IN"] as const;
export type SupportedUiLocale = (typeof SUPPORTED_UI_LOCALES)[number];

export const DEFAULT_UI_LOCALE: SupportedUiLocale = "en";
export const UI_LOCALE_COOKIE = "opportunityos_locale";

const BASE_LOCALE_DEFAULTS: Record<string, SupportedUiLocale> = {
  en: "en",
  ta: "ta-IN",
  hi: "hi-IN",
};

const RTL_PREFIXES = new Set(["ar", "he", "fa", "ur"]);

export function isRtlLocale(locale: string | null | undefined): boolean {
  if (!locale) return false;
  const base = locale.trim().toLowerCase().split("-")[0];
  return RTL_PREFIXES.has(base);
}

export function resolveUiLocale(candidate: string | null | undefined): SupportedUiLocale {
  if (!candidate) return DEFAULT_UI_LOCALE;
  const normalized = candidate.trim().replace("_", "-").split(",")[0]?.split(";")[0]?.trim() ?? "";
  const lower = normalized.toLowerCase();

  for (const supported of SUPPORTED_UI_LOCALES) {
    if (supported.toLowerCase() === lower) {
      return supported;
    }
  }

  const base = lower.split("-")[0] ?? "";
  return BASE_LOCALE_DEFAULTS[base] ?? DEFAULT_UI_LOCALE;
}

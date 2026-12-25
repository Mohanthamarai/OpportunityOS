export const SUPPORTED_UI_LOCALES = ["en", "ta-IN", "hi-IN"] as const;
export type SupportedUiLocale = (typeof SUPPORTED_UI_LOCALES)[number];

export const DEFAULT_UI_LOCALE: SupportedUiLocale = "en";
export const UI_LOCALE_COOKIE = "opportunityos_locale";

export const UI_LOCALE_LABELS: Record<SupportedUiLocale, string> = {
  en: "English",
  "ta-IN": "தமிழ்",
  "hi-IN": "हिन्दी",
};

const BASE_LOCALE_DEFAULTS: Record<string, SupportedUiLocale> = {
  en: "en",
  ta: "ta-IN",
  hi: "hi-IN",
};

const RTL_PREFIXES = new Set(["ar", "he", "fa", "ur"]);

export function isSupportedUiLocale(value: string | null | undefined): value is SupportedUiLocale {
  if (!value) return false;
  return (SUPPORTED_UI_LOCALES as readonly string[]).includes(value);
}

export function isRtlLocale(locale: string | null | undefined): boolean {
  if (!locale) return false;
  const base = locale.trim().toLowerCase().split("-")[0];
  return RTL_PREFIXES.has(base);
}

function matchSingleLocale(raw: string): SupportedUiLocale | null {
  const normalized = raw.trim().replace(/_/g, "-").toLowerCase();
  if (!normalized || normalized === "*") return null;

  for (const supported of SUPPORTED_UI_LOCALES) {
    if (supported.toLowerCase() === normalized) {
      return supported;
    }
  }
  const base = normalized.split("-")[0] ?? "";
  return BASE_LOCALE_DEFAULTS[base] ?? null;
}

/**
 * Parse an HTTP Accept-Language header honoring RFC 9110 quality (`;q=`) weights.
 * Entries with `q=0` are excluded. Falls back to `DEFAULT_UI_LOCALE`.
 */
export function resolveAcceptLanguage(header: string | null | undefined): SupportedUiLocale {
  if (!header || !header.trim()) return DEFAULT_UI_LOCALE;

  const entries = header
    .split(",")
    .map((part, index) => {
      const segments = part.trim().split(";");
      const tag = segments[0]?.trim() ?? "";
      let q = 1.0;
      for (let i = 1; i < segments.length; i++) {
        const param = segments[i]?.trim().toLowerCase() ?? "";
        if (param.startsWith("q=")) {
          const parsed = Number.parseFloat(param.slice(2));
          if (Number.isFinite(parsed) && parsed >= 0 && parsed <= 1) {
            q = parsed;
          } else {
            q = 0;
          }
        }
      }
      return { tag, q, index };
    })
    .filter((entry) => entry.tag.length > 0 && entry.q > 0)
    .sort((a, b) => (b.q !== a.q ? b.q - a.q : a.index - b.index));

  for (const entry of entries) {
    const matched = matchSingleLocale(entry.tag);
    if (matched) return matched;
  }
  return DEFAULT_UI_LOCALE;
}

export function resolveUiLocale(candidate: string | null | undefined): SupportedUiLocale {
  if (!candidate) return DEFAULT_UI_LOCALE;
  return resolveAcceptLanguage(candidate);
}

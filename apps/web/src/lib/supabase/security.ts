export interface HardenedCookieOptions {
  path: string;
  httpOnly: boolean;
  secure: boolean;
  sameSite: "lax";
  maxAge?: number;
  expires?: Date;
}

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const ALLOWED_BFF_PREFIXES = ["me", "organizer", "admin"];

export type AppOriginResult =
  | { ok: true; origin: string; isHttpsProd: boolean }
  | { ok: false; error: string };

/**
 * Validate APP_ORIGIN strictly in production without ever falling back to
 * request-controlled Host headers.
 */
export function resolveValidatedAppOrigin(fallbackUrl?: string): AppOriginResult {
  const isProd = process.env.NODE_ENV === "production";
  const configured = process.env.APP_ORIGIN?.trim();

  if (configured) {
    const trimmed = configured.replace(/\/$/, "");
    let parsed: URL;
    try {
      parsed = new URL(trimmed);
    } catch {
      return { ok: false, error: "APP_ORIGIN is malformed." };
    }
    if (parsed.username || parsed.password || parsed.pathname !== "/" || parsed.search || parsed.hash) {
      return { ok: false, error: "APP_ORIGIN must be a bare origin without path, query, or userinfo." };
    }
    if (isProd && parsed.protocol !== "https:") {
      return { ok: false, error: "APP_ORIGIN must use HTTPS in production." };
    }
    if (!["https:", "http:"].includes(parsed.protocol)) {
      return { ok: false, error: "APP_ORIGIN must use HTTP or HTTPS." };
    }
    return { ok: true, origin: parsed.origin, isHttpsProd: isProd && parsed.protocol === "https:" };
  }

  if (isProd) {
    return { ok: false, error: "APP_ORIGIN must be explicitly configured in production." };
  }

  if (fallbackUrl) {
    try {
      return { ok: true, origin: new URL(fallbackUrl).origin, isHttpsProd: false };
    } catch {
      // fall through to localhost default in development/test
    }
  }
  return { ok: true, origin: "http://localhost:3000", isHttpsProd: false };
}

export function getAppOrigin(fallbackUrl?: string): string {
  const res = resolveValidatedAppOrigin(fallbackUrl);
  if (!res.ok) {
    throw new Error(res.error);
  }
  return res.origin;
}

export function isHttpsProduction(appOrigin: string): boolean {
  return process.env.NODE_ENV === "production" && appOrigin.startsWith("https://");
}

export function getCookiePrefix(appOrigin: string): string {
  return isHttpsProduction(appOrigin) ? "__Host-" : "";
}

export function toExternalCookieName(name: string, prefix: string): string {
  if (!prefix || name.startsWith(prefix)) return name;
  return `${prefix}${name}`;
}

export function fromExternalCookieName(name: string, prefix: string): string {
  if (prefix && name.startsWith(prefix)) {
    return name.slice(prefix.length);
  }
  return name;
}

export function hardenCookieOptions(
  options: Record<string, unknown> | undefined,
  appOrigin: string,
): HardenedCookieOptions {
  const hardened: HardenedCookieOptions = {
    path: "/",
    httpOnly: true,
    secure: isHttpsProduction(appOrigin),
    sameSite: "lax",
  };
  if (typeof options?.maxAge === "number") {
    hardened.maxAge = options.maxAge;
  }
  if (options?.expires instanceof Date) {
    hardened.expires = options.expires;
  }
  // Explicitly omit `domain` so cookies remain strictly host-only (required for __Host-).
  return hardened;
}

export function validateSafeInternalRedirect(next: string | null | undefined): string {
  if (!next || typeof next !== "string") return "/";
  const trimmed = next.trim();
  if (!trimmed.startsWith("/")) return "/";
  if (trimmed.startsWith("//") || trimmed.startsWith("/\\")) return "/";
  if (trimmed.includes("\\") || /[\r\n\0]/.test(trimmed)) return "/";
  try {
    const parsed = new URL(trimmed, "http://internal.local");
    if (parsed.origin !== "http://internal.local") return "/";
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return "/";
  }
}

export function verifySameOriginMutation(
  method: string,
  headers: Headers,
  expectedOrigin: string,
): { ok: true } | { ok: false; reason: string } {
  if (!UNSAFE_METHODS.has(method.toUpperCase())) {
    return { ok: true };
  }

  const secFetchSite = headers.get("sec-fetch-site")?.toLowerCase();
  if (secFetchSite === "cross-site") {
    return { ok: false, reason: "Cross-site mutation request rejected." };
  }

  const originHeader = headers.get("origin");
  if (originHeader) {
    if (originHeader.replace(/\/$/, "") !== expectedOrigin.replace(/\/$/, "")) {
      return { ok: false, reason: "Request Origin does not match application origin." };
    }
    return { ok: true };
  }

  const referer = headers.get("referer");
  if (referer) {
    try {
      const refOrigin = new URL(referer).origin;
      if (refOrigin === expectedOrigin.replace(/\/$/, "")) {
        return { ok: true };
      }
    } catch {
      // invalid referer treated as mismatch
    }
    return { ok: false, reason: "Request Referer does not match application origin." };
  }

  return { ok: false, reason: "Missing Origin header on state-changing request." };
}

export function resolveAllowedBffPath(segments: string[] | undefined): string | null {
  if (!Array.isArray(segments) || segments.length === 0) return null;
  const decoded: string[] = [];
  for (const raw of segments) {
    let seg: string;
    try {
      seg = decodeURIComponent(raw);
    } catch {
      return null;
    }
    if (
      !seg ||
      seg === "." ||
      seg === ".." ||
      seg.includes("/") ||
      seg.includes("\\") ||
      seg.includes("\0") ||
      /[\r\n]/.test(seg)
    ) {
      return null;
    }
    decoded.push(seg);
  }
  const root = decoded[0];
  if (!ALLOWED_BFF_PREFIXES.includes(root)) return null;
  return `/api/v1/${decoded.map((s) => encodeURIComponent(s)).join("/")}`;
}

/**
 * Only forward a client IP when the deployment explicitly confirms its edge proxy
 * overwrites/sanitizes ingress headers (TRUST_INCOMING_PROXY_HEADERS=true).
 * Never blindly forward arbitrary browser-supplied X-Forwarded-For values.
 */
export function extractTrustedClientIp(headers: Headers): string | null {
  if (process.env.TRUST_INCOMING_PROXY_HEADERS !== "true") {
    return null;
  }
  const realIp = headers.get("x-real-ip")?.trim();
  if (realIp && /^[0-9a-fA-F:.]{3,45}$/.test(realIp)) {
    return realIp;
  }
  const xff = headers.get("x-forwarded-for");
  if (!xff) return null;
  const hops = xff
    .split(",")
    .map((h) => h.trim())
    .filter((h) => /^[0-9a-fA-F:.]{3,45}$/.test(h));
  return hops.length > 0 ? hops[hops.length - 1] : null;
}

export function getInternalApiBase(): string {
  const base = process.env.NEXT_INTERNAL_API_BASE_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL;
  return (base ?? "http://localhost:8000").replace(/\/$/, "");
}

export function getNoStoreHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra);
  headers.set("Cache-Control", "no-store, private");
  headers.set("Vary", "Cookie, Origin");
  return headers;
}

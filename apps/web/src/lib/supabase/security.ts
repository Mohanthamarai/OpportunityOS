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

export function getAppOrigin(fallbackUrl?: string): string {
  const configured = process.env.APP_ORIGIN?.trim();
  if (configured) {
    return configured.replace(/\/$/, "");
  }
  if (fallbackUrl) {
    try {
      return new URL(fallbackUrl).origin;
    } catch {
      // fall through to localhost default
    }
  }
  return "http://localhost:3000";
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

import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import type { NextRequest, NextResponse } from "next/server";

import {
  fromExternalCookieName,
  getAppOrigin,
  getCookiePrefix,
  hardenCookieOptions,
  toExternalCookieName,
} from "./security";

export interface SupabaseEnvConfig {
  url: string;
  publishableKey: string;
}

export function getSupabaseConfig(): SupabaseEnvConfig | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim();
  const publishableKey = (
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ??
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
  )?.trim();
  if (!url || !publishableKey) return null;
  return { url, publishableKey };
}

export async function createSupabaseServerClient(appOriginInput?: string) {
  const cfg = getSupabaseConfig();
  if (!cfg) return null;

  const appOrigin = getAppOrigin(appOriginInput);
  const prefix = getCookiePrefix(appOrigin);
  const cookieStore = await cookies();

  return createServerClient(cfg.url, cfg.publishableKey, {
    cookies: {
      getAll() {
        return cookieStore.getAll().map((c) => ({
          name: fromExternalCookieName(c.name, prefix),
          value: c.value,
        }));
      },
      setAll(cookiesToSet) {
        try {
          for (const { name, value, options } of cookiesToSet) {
            cookieStore.set(
              toExternalCookieName(name, prefix),
              value,
              hardenCookieOptions(options, appOrigin),
            );
          }
        } catch {
          // Called inside a Server Component where cookie mutation is handled by middleware.
        }
      },
    },
  });
}

export function createSupabaseMiddlewareClient(request: NextRequest, response: NextResponse) {
  const cfg = getSupabaseConfig();
  if (!cfg) return null;

  const appOrigin = getAppOrigin(request.url);
  const prefix = getCookiePrefix(appOrigin);

  return createServerClient(cfg.url, cfg.publishableKey, {
    cookies: {
      getAll() {
        return request.cookies.getAll().map((c) => ({
          name: fromExternalCookieName(c.name, prefix),
          value: c.value,
        }));
      },
      setAll(cookiesToSet) {
        for (const { name, value, options } of cookiesToSet) {
          const extName = toExternalCookieName(name, prefix);
          const hardened = hardenCookieOptions(options, appOrigin);
          request.cookies.set(extName, value);
          response.cookies.set(extName, value, hardened);
        }
      },
    },
  });
}

export function clearSupabaseCookiesOnResponse(
  request: NextRequest,
  response: NextResponse,
): void {
  const appOrigin = getAppOrigin(request.url);
  const prefix = getCookiePrefix(appOrigin);
  const baseHardened = hardenCookieOptions({ maxAge: 0 }, appOrigin);

  for (const cookie of request.cookies.getAll()) {
    const internal = fromExternalCookieName(cookie.name, prefix);
    if (internal.startsWith("sb-")) {
      response.cookies.set(cookie.name, "", baseHardened);
    }
  }
}

export function extractSafeRole(user: { app_metadata?: Record<string, unknown> } | null): string {
  const role = user?.app_metadata?.role;
  if (typeof role === "string" && ["user", "auditor", "reviewer", "admin"].includes(role)) {
    return role;
  }
  return "user";
}

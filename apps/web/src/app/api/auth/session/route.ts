import { NextResponse, type NextRequest } from "next/server";

import {
  getInternalApiBase,
  getNoStoreHeaders,
  resolveValidatedAppOrigin,
} from "@/lib/supabase/security";
import {
  clearSupabaseCookiesOnResponse,
  createSupabaseMiddlewareClient,
} from "@/lib/supabase/server";

export async function GET(request: NextRequest) {
  const originRes = resolveValidatedAppOrigin(request.url);
  if (!originRes.ok) {
    return NextResponse.json(
      { detail: originRes.error },
      { status: 503, headers: getNoStoreHeaders() },
    );
  }

  const cookieCarrier = NextResponse.next();
  const supabase = createSupabaseMiddlewareClient(request, cookieCarrier);
  if (!supabase) {
    return NextResponse.json(
      { authenticated: false, user: null, configured: false },
      { status: 200, headers: getNoStoreHeaders() },
    );
  }

  const { data, error } = await supabase.auth.getUser();
  if (error || !data.user) {
    const unauth = NextResponse.json(
      { authenticated: false, user: null, configured: true },
      { status: 200, headers: getNoStoreHeaders() },
    );
    if (error) {
      clearSupabaseCookiesOnResponse(request, unauth);
    }
    return unauth;
  }

  // Obtain authoritative display role ONLY from FastAPI (PostgreSQL users.role).
  // Anonymous guest sessions always have role='user' and never query privileged roles.
  const isAnonymous = data.user.is_anonymous === true;
  let authoritativeRole: string | null = isAnonymous ? "user" : null;
  const { data: sessionData } = await supabase.auth.getSession();
  const accessToken = sessionData.session?.access_token;
  if (!isAnonymous && accessToken) {
    try {
      const meResp = await fetch(`${getInternalApiBase()}/api/v1/me`, {
        method: "GET",
        headers: { Authorization: `Bearer ${accessToken}` },
        cache: "no-store",
        signal: AbortSignal.timeout(5_000),
      });
      if (meResp.ok) {
        const me = (await meResp.json()) as { role?: unknown };
        if (typeof me.role === "string") {
          authoritativeRole = me.role;
        }
      }
    } catch {
      authoritativeRole = null;
    }
  }

  const response = NextResponse.json(
    {
      authenticated: true,
      configured: true,
      is_anonymous: isAnonymous,
      user: {
        id: data.user.id,
        email: data.user.email ?? null,
        email_confirmed: Boolean(data.user.email_confirmed_at),
        is_anonymous: isAnonymous,
        role: authoritativeRole,
      },
    },
    { status: 200, headers: getNoStoreHeaders() },
  );
  for (const cookie of cookieCarrier.cookies.getAll()) {
    response.cookies.set(cookie);
  }
  return response;
}

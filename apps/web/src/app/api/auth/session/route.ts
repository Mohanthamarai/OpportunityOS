import { NextResponse, type NextRequest } from "next/server";

import { getNoStoreHeaders } from "@/lib/supabase/security";
import {
  clearSupabaseCookiesOnResponse,
  createSupabaseMiddlewareClient,
  extractSafeRole,
} from "@/lib/supabase/server";

export async function GET(request: NextRequest) {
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

  const response = NextResponse.json(
    {
      authenticated: true,
      configured: true,
      user: {
        id: data.user.id,
        email: data.user.email ?? null,
        role: extractSafeRole(data.user),
      },
    },
    { status: 200, headers: getNoStoreHeaders() },
  );
  for (const cookie of cookieCarrier.cookies.getAll()) {
    response.cookies.set(cookie);
  }
  return response;
}

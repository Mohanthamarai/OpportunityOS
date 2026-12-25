import { NextResponse, type NextRequest } from "next/server";

import {
  getNoStoreHeaders,
  resolveValidatedAppOrigin,
  verifySameOriginMutation,
} from "@/lib/supabase/security";
import {
  clearSupabaseCookiesOnResponse,
  createSupabaseMiddlewareClient,
} from "@/lib/supabase/server";

export async function POST(request: NextRequest) {
  const originRes = resolveValidatedAppOrigin(request.url);
  if (!originRes.ok) {
    return NextResponse.json(
      { detail: originRes.error },
      { status: 503, headers: getNoStoreHeaders() },
    );
  }
  const csrf = verifySameOriginMutation("POST", request.headers, originRes.origin);
  if (!csrf.ok) {
    return NextResponse.json(
      { detail: csrf.reason },
      { status: 403, headers: getNoStoreHeaders() },
    );
  }

  const finalResponse = NextResponse.json(
    { authenticated: false },
    { status: 200, headers: getNoStoreHeaders() },
  );
  const supabase = createSupabaseMiddlewareClient(request, finalResponse);
  if (supabase) {
    await supabase.auth.signOut({ scope: "local" }).catch(() => undefined);
  }
  clearSupabaseCookiesOnResponse(request, finalResponse);
  return finalResponse;
}

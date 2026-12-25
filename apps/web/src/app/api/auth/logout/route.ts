import { NextResponse, type NextRequest } from "next/server";

import {
  getAppOrigin,
  getNoStoreHeaders,
  verifySameOriginMutation,
} from "@/lib/supabase/security";
import {
  clearSupabaseCookiesOnResponse,
  createSupabaseMiddlewareClient,
} from "@/lib/supabase/server";

export async function POST(request: NextRequest) {
  const appOrigin = getAppOrigin(request.url);
  const csrf = verifySameOriginMutation("POST", request.headers, appOrigin);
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

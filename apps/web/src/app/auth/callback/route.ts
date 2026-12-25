import { NextResponse, type NextRequest } from "next/server";

import { getAppOrigin, validateSafeInternalRedirect } from "@/lib/supabase/security";
import { createSupabaseMiddlewareClient } from "@/lib/supabase/server";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const code = searchParams.get("code");
  const tokenHash = searchParams.get("token_hash");
  const type = searchParams.get("type");
  const nextPath = validateSafeInternalRedirect(searchParams.get("next"));
  const appOrigin = getAppOrigin(request.url);

  const redirectUrl = new URL(nextPath, appOrigin);
  const response = NextResponse.redirect(redirectUrl);
  const supabase = createSupabaseMiddlewareClient(request, response);
  if (!supabase) {
    return NextResponse.redirect(new URL("/login?error=auth_unconfigured", appOrigin));
  }

  if (code) {
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (error) {
      return NextResponse.redirect(new URL("/login?error=callback_failed", appOrigin));
    }
    return response;
  }

  if (tokenHash && type) {
    const allowedTypes = new Set(["signup", "recovery", "email", "magiclink", "invite"]);
    if (!allowedTypes.has(type)) {
      return NextResponse.redirect(new URL("/login?error=invalid_link", appOrigin));
    }
    const { error } = await supabase.auth.verifyOtp({
      token_hash: tokenHash,
      type: type as "signup" | "recovery" | "email" | "magiclink" | "invite",
    });
    if (error) {
      return NextResponse.redirect(new URL("/login?error=callback_failed", appOrigin));
    }
    return response;
  }

  return NextResponse.redirect(new URL("/login?error=missing_code", appOrigin));
}

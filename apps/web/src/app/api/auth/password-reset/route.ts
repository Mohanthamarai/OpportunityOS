import { NextResponse, type NextRequest } from "next/server";

import {
  getNoStoreHeaders,
  resolveValidatedAppOrigin,
  verifySameOriginMutation,
} from "@/lib/supabase/security";
import { createSupabaseMiddlewareClient } from "@/lib/supabase/server";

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

  let body: { email?: unknown };
  try {
    body = (await request.json()) as { email?: unknown };
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON request body." },
      { status: 400, headers: getNoStoreHeaders() },
    );
  }

  const email = typeof body.email === "string" ? body.email.trim() : "";
  if (!email) {
    return NextResponse.json(
      { detail: "Email is required." },
      { status: 422, headers: getNoStoreHeaders() },
    );
  }

  const cookieCarrier = NextResponse.next();
  const supabase = createSupabaseMiddlewareClient(request, cookieCarrier);
  if (!supabase) {
    return NextResponse.json(
      { detail: "Authentication service is not configured." },
      { status: 503, headers: getNoStoreHeaders() },
    );
  }

  await supabase.auth
    .resetPasswordForEmail(email, {
      redirectTo: `${originRes.origin}/auth/callback?next=/profile`,
    })
    .catch(() => undefined);

  // Always return a generic success response to prevent account enumeration.
  return NextResponse.json(
    {
      detail: "If an account exists for that email, a password reset link has been sent.",
    },
    { status: 200, headers: getNoStoreHeaders() },
  );
}

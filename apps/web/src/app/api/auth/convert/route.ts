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

  let body: { email?: unknown; password?: unknown };
  try {
    body = (await request.json()) as { email?: unknown; password?: unknown };
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON request body." },
      { status: 400, headers: getNoStoreHeaders() },
    );
  }

  const email = typeof body.email === "string" ? body.email.trim() : "";
  const password = typeof body.password === "string" ? body.password : "";
  if (!email || password.length < 8) {
    return NextResponse.json(
      { detail: "Valid email and password (minimum 8 characters) are required." },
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

  const { data: userData, error: userError } = await supabase.auth.getUser();
  if (userError || !userData.user) {
    return NextResponse.json(
      { detail: "Authentication required." },
      { status: 401, headers: getNoStoreHeaders() },
    );
  }
  if (!userData.user.is_anonymous) {
    return NextResponse.json(
      { detail: "Account is already permanent." },
      { status: 409, headers: getNoStoreHeaders() },
    );
  }

  // Convert anonymous user in place, preserving user.id and all saved data.
  // With Confirm Email enabled, Supabase keeps the account anonymous until confirmed.
  const { data, error } = await supabase.auth.updateUser(
    { email, password },
    { emailRedirectTo: `${originRes.origin}/auth/callback?next=/profile` },
  );
  if (error || !data.user) {
    return NextResponse.json(
      { detail: "Unable to link email and password. Please verify your details and try again." },
      { status: 400, headers: getNoStoreHeaders() },
    );
  }

  const finalResponse = NextResponse.json(
    {
      ok: true,
      email_confirmation_required: !data.user.email_confirmed_at,
      user: {
        id: data.user.id,
        email: data.user.email ?? email,
        email_confirmed: Boolean(data.user.email_confirmed_at),
        is_anonymous: Boolean(data.user.is_anonymous),
      },
    },
    { status: 200, headers: getNoStoreHeaders() },
  );
  for (const cookie of cookieCarrier.cookies.getAll()) {
    finalResponse.cookies.set(cookie);
  }
  return finalResponse;
}

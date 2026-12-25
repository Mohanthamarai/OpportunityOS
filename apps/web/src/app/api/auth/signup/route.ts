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

  const { data, error } = await supabase.auth.signUp({
    email,
    password,
    options: { emailRedirectTo: `${originRes.origin}/auth/callback` },
  });
  if (error) {
    return NextResponse.json(
      { detail: "Unable to create account. Please verify your details and try again." },
      { status: 400, headers: getNoStoreHeaders() },
    );
  }

  const hasSession = Boolean(data.session && data.user);
  const finalResponse = NextResponse.json(
    {
      authenticated: hasSession,
      email_confirmation_required: !hasSession,
      user:
        hasSession && data.user
          ? {
              id: data.user.id,
              email: data.user.email ?? null,
              email_confirmed: Boolean(data.user.email_confirmed_at),
            }
          : null,
    },
    { status: hasSession ? 201 : 202, headers: getNoStoreHeaders() },
  );
  for (const cookie of cookieCarrier.cookies.getAll()) {
    finalResponse.cookies.set(cookie);
  }
  return finalResponse;
}

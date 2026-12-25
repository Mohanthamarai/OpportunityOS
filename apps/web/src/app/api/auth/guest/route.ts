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

  let captchaToken: string | undefined;
  try {
    const raw = await request.text();
    if (raw) {
      const parsed = JSON.parse(raw) as { captchaToken?: unknown };
      if (typeof parsed.captchaToken === "string" && parsed.captchaToken.trim()) {
        captchaToken = parsed.captchaToken.trim();
      }
    }
  } catch {
    return NextResponse.json(
      { detail: "Invalid JSON request body." },
      { status: 400, headers: getNoStoreHeaders() },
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

  // Forward optional CAPTCHA/Turnstile token to Supabase Auth for abuse protection.
  const { data, error } = await supabase.auth.signInAnonymously(
    captchaToken ? { options: { captchaToken } } : undefined,
  );
  if (error || !data.user) {
    return NextResponse.json(
      { detail: "Unable to start guest session." },
      { status: 403, headers: getNoStoreHeaders() },
    );
  }

  const finalResponse = NextResponse.json(
    {
      authenticated: true,
      is_anonymous: true,
      user: {
        id: data.user.id,
        email: null,
        email_confirmed: false,
        is_anonymous: true,
        role: "user",
      },
    },
    { status: 201, headers: getNoStoreHeaders() },
  );
  for (const cookie of cookieCarrier.cookies.getAll()) {
    finalResponse.cookies.set(cookie);
  }
  return finalResponse;
}

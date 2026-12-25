import { NextResponse, type NextRequest } from "next/server";

import {
  getAppOrigin,
  getNoStoreHeaders,
  verifySameOriginMutation,
} from "@/lib/supabase/security";
import { createSupabaseMiddlewareClient, extractSafeRole } from "@/lib/supabase/server";

export async function POST(request: NextRequest) {
  const appOrigin = getAppOrigin(request.url);
  const csrf = verifySameOriginMutation("POST", request.headers, appOrigin);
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
  if (!email || !password) {
    return NextResponse.json(
      { detail: "Email and password are required." },
      { status: 422, headers: getNoStoreHeaders() },
    );
  }

  const response = NextResponse.json({ ok: true }, { headers: getNoStoreHeaders() });
  const supabase = createSupabaseMiddlewareClient(request, response);
  if (!supabase) {
    return NextResponse.json(
      { detail: "Authentication service is not configured." },
      { status: 503, headers: getNoStoreHeaders() },
    );
  }

  const { data, error } = await supabase.auth.signInWithPassword({ email, password });
  if (error || !data.user) {
    return NextResponse.json(
      { detail: "Invalid email or password." },
      { status: 401, headers: getNoStoreHeaders() },
    );
  }

  const finalResponse = NextResponse.json(
    {
      authenticated: true,
      user: {
        id: data.user.id,
        email: data.user.email ?? null,
        role: extractSafeRole(data.user),
      },
    },
    { status: 200, headers: getNoStoreHeaders() },
  );
  for (const cookie of response.cookies.getAll()) {
    finalResponse.cookies.set(cookie);
  }
  return finalResponse;
}

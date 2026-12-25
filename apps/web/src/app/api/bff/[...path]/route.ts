import { NextResponse, type NextRequest } from "next/server";

import {
  extractTrustedClientIp,
  getInternalApiBase,
  getNoStoreHeaders,
  resolveAllowedBffPath,
  resolveValidatedAppOrigin,
  verifySameOriginMutation,
} from "@/lib/supabase/security";
import {
  clearSupabaseCookiesOnResponse,
  createSupabaseMiddlewareClient,
} from "@/lib/supabase/server";

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

async function proxyToFastApi(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  const backendPath = resolveAllowedBffPath(path);
  if (!backendPath) {
    return NextResponse.json(
      { detail: "BFF route is not allowed." },
      { status: 404, headers: getNoStoreHeaders() },
    );
  }

  const originRes = resolveValidatedAppOrigin(request.url);
  if (!originRes.ok) {
    return NextResponse.json(
      { detail: originRes.error },
      { status: 503, headers: getNoStoreHeaders() },
    );
  }
  const csrf = verifySameOriginMutation(request.method, request.headers, originRes.origin);
  if (!csrf.ok) {
    return NextResponse.json(
      { detail: csrf.reason },
      { status: 403, headers: getNoStoreHeaders() },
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

  // Cryptographically validate and refresh session (never trust getSession() alone).
  const { data: userData, error: userError } = await supabase.auth.getUser();
  if (userError || !userData.user) {
    const unauth = NextResponse.json(
      { detail: "Authentication required." },
      { status: 401, headers: getNoStoreHeaders() },
    );
    clearSupabaseCookiesOnResponse(request, unauth);
    return unauth;
  }

  // Anonymous guest sessions can never access admin routes.
  if (backendPath.startsWith("/api/v1/admin/") && userData.user.is_anonymous === true) {
    return NextResponse.json(
      { detail: "A permanent account is required for administrative access." },
      { status: 403, headers: getNoStoreHeaders() },
    );
  }

  // Email confirmation policy: organizer submissions require a confirmed,
  // non-anonymous permanent account verified directly against Supabase Auth.
  if (
    backendPath.startsWith("/api/v1/organizer/") &&
    UNSAFE_METHODS.has(request.method.toUpperCase()) &&
    (userData.user.is_anonymous === true || !userData.user.email_confirmed_at)
  ) {
    return NextResponse.json(
      { detail: "A confirmed permanent account is required before submitting opportunities." },
      { status: 403, headers: getNoStoreHeaders() },
    );
  }

  const { data: sessionData } = await supabase.auth.getSession();
  const accessToken = sessionData.session?.access_token;
  if (!accessToken) {
    const unauth = NextResponse.json(
      { detail: "Authentication session expired." },
      { status: 401, headers: getNoStoreHeaders() },
    );
    clearSupabaseCookiesOnResponse(request, unauth);
    return unauth;
  }

  const upstreamUrl = new URL(`${getInternalApiBase()}${backendPath}`);
  upstreamUrl.search = new URL(request.url).search;

  const upstreamHeaders = new Headers();
  upstreamHeaders.set("Authorization", `Bearer ${accessToken}`);
  const contentType = request.headers.get("content-type");
  if (contentType) {
    upstreamHeaders.set("Content-Type", contentType);
  }
  const accept = request.headers.get("accept");
  if (accept) {
    upstreamHeaders.set("Accept", accept);
  }
  // Never blindly forward browser-supplied X-Forwarded-For values.
  const trustedClientIp = extractTrustedClientIp(request.headers);
  if (trustedClientIp) {
    upstreamHeaders.set("X-Forwarded-For", trustedClientIp);
  }

  const hasBody = !["GET", "HEAD", "DELETE"].includes(request.method.toUpperCase());
  const body = hasBody ? await request.arrayBuffer() : undefined;

  let upstreamResp: Response;
  try {
    upstreamResp = await fetch(upstreamUrl, {
      method: request.method,
      headers: upstreamHeaders,
      body: body && body.byteLength > 0 ? body : undefined,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    return NextResponse.json(
      { detail: "Unable to reach the OpportunityOS API." },
      { status: 502, headers: getNoStoreHeaders() },
    );
  }

  const respHeaders = getNoStoreHeaders();
  const upstreamCT = upstreamResp.headers.get("content-type");
  if (upstreamCT) respHeaders.set("Content-Type", upstreamCT);
  const retryAfter = upstreamResp.headers.get("retry-after");
  if (retryAfter) respHeaders.set("Retry-After", retryAfter);

  let finalResp: NextResponse;
  if (upstreamResp.status === 204) {
    finalResp = new NextResponse(null, { status: 204, headers: respHeaders });
  } else {
    const respBytes = await upstreamResp.arrayBuffer();
    finalResp = new NextResponse(respBytes, {
      status: upstreamResp.status,
      headers: respHeaders,
    });
  }

  for (const cookie of cookieCarrier.cookies.getAll()) {
    finalResp.cookies.set(cookie);
  }
  return finalResp;
}

export const GET = proxyToFastApi;
export const POST = proxyToFastApi;
export const PUT = proxyToFastApi;
export const PATCH = proxyToFastApi;
export const DELETE = proxyToFastApi;

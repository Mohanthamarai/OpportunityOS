import { NextResponse, type NextRequest } from "next/server";

import { createSupabaseMiddlewareClient } from "@/lib/supabase/server";

export async function middleware(request: NextRequest) {
  const response = NextResponse.next({ request });
  const supabase = createSupabaseMiddlewareClient(request, response);
  if (!supabase) {
    return response;
  }

  // Always call getUser() (never getSession() alone) so tokens are cryptographically
  // revalidated and rotated cookies are persisted onto the outgoing response.
  await supabase.auth.getUser();
  return response;
}

// Strictly scoped to authenticated, BFF, and auth routes so public discovery
// pages remain statically prerendered without dynamic cookie reads.
export const config = {
  matcher: [
    "/saved/:path*",
    "/applications/:path*",
    "/calendar/:path*",
    "/notifications/:path*",
    "/profile/:path*",
    "/submit/:path*",
    "/admin/:path*",
    "/api/bff/:path*",
    "/api/auth/:path*",
  ],
};

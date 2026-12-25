"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Lock, LogIn, LogOut } from "lucide-react";

import { clearLegacyStoredToken, logoutSession } from "@/lib/api";

interface AuthBannerProps {
  title?: string;
  message?: string;
  onTokenChange?: () => void;
}

export function AuthBanner({
  title = "Sign in required",
  message = "This section displays your personal OpportunityOS data. Sign in to view and manage your private records.",
}: AuthBannerProps) {
  const pathname = usePathname();
  const loginHref = pathname && pathname !== "/login"
    ? `/login?next=${encodeURIComponent(pathname)}`
    : "/login";

  useEffect(() => {
    clearLegacyStoredToken();
  }, []);

  return (
    <section
      aria-live="polite"
      className="mx-auto max-w-2xl rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm"
    >
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600">
        <Lock className="h-5 w-5" aria-hidden="true" />
      </div>
      <h2 className="mt-4 text-lg font-semibold text-slate-900">{title}</h2>
      <p className="mt-2 text-sm text-slate-600">{message}</p>
      <p className="mt-2 text-xs text-slate-500">
        OpportunityOS strictly isolates personal data per authenticated user using secure
        server-side session cookies and never exposes tokens to browser storage.
      </p>

      <div className="mt-6 flex justify-center">
        <Link
          href={loginHref}
          className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-brand-700"
        >
          <LogIn className="h-4 w-4" aria-hidden="true" />
          Sign in
        </Link>
      </div>
    </section>
  );
}

export function SessionTokenIndicator({ onCleared }: { onCleared?: () => void }) {
  const [signingOut, setSigningOut] = useState(false);

  const handleLogout = async () => {
    setSigningOut(true);
    await logoutSession();
    setSigningOut(false);
    onCleared?.();
  };

  return (
    <button
      type="button"
      disabled={signingOut}
      onClick={() => void handleLogout()}
      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 disabled:opacity-60"
    >
      <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
      {signingOut ? "Signing out..." : "Sign out"}
    </button>
  );
}

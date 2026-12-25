"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Lock, LogIn, LogOut, UserCheck } from "lucide-react";

import { clearLegacyStoredToken, logoutSession } from "@/lib/api";

interface AuthBannerProps {
  title?: string;
  message?: string;
  allowGuest?: boolean;
  onTokenChange?: () => void;
}

export function AuthBanner({
  title = "Sign in required",
  message = "This section displays your personal OpportunityOS data. Sign in or continue as a guest to save opportunities.",
  allowGuest = true,
  onTokenChange,
}: AuthBannerProps) {
  const pathname = usePathname();
  const [guestLoading, setGuestLoading] = useState(false);
  const [guestError, setGuestError] = useState<string | null>(null);

  const loginHref =
    pathname && pathname !== "/login"
      ? `/login?next=${encodeURIComponent(pathname)}`
      : "/login";

  useEffect(() => {
    clearLegacyStoredToken();
  }, []);

  const handleContinueAsGuest = async () => {
    setGuestLoading(true);
    setGuestError(null);
    try {
      const res = await fetch("/api/auth/guest", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { detail?: string };
        setGuestError(body.detail ?? "Unable to start guest session.");
        return;
      }
      onTokenChange?.();
    } catch {
      setGuestError("Unable to reach the authentication service.");
    } finally {
      setGuestLoading(false);
    }
  };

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
        server-side HttpOnly cookies and never exposes tokens to browser storage.
      </p>

      {guestError ? (
        <p role="alert" className="mt-3 text-xs font-medium text-rose-700">
          {guestError}
        </p>
      ) : null}

      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <Link
          href={loginHref}
          className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-brand-700"
        >
          <LogIn className="h-4 w-4" aria-hidden="true" />
          Sign in
        </Link>
        {allowGuest ? (
          <button
            type="button"
            disabled={guestLoading}
            onClick={() => void handleContinueAsGuest()}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            <UserCheck className="h-4 w-4" aria-hidden="true" />
            {guestLoading ? "Starting guest..." : "Continue as guest"}
          </button>
        ) : null}
      </div>

      {allowGuest ? (
        <p className="mt-3 text-[11px] text-slate-500">
          Guest sessions stay in this browser until you link an email and password on Profile.
          Signing out or clearing cookies removes access to guest saves.
        </p>
      ) : null}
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

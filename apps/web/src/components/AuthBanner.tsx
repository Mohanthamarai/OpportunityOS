"use client";

import { useState } from "react";
import { KeyRound, Lock, LogOut } from "lucide-react";
import { clearStoredAccessToken, getStoredAccessToken, setStoredAccessToken } from "@/lib/api";

interface AuthBannerProps {
  title?: string;
  message?: string;
  onTokenChange?: () => void;
}

export function AuthBanner({
  title = "Sign in required",
  message = "This section displays your personal OpportunityOS data. Connect your session token to view and manage your private records.",
  onTokenChange,
}: AuthBannerProps) {
  const [tokenInput, setTokenInput] = useState("");
  const [showTokenForm, setShowTokenForm] = useState(false);

  const handleConnect = (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenInput.trim()) return;
    setStoredAccessToken(tokenInput.trim());
    setTokenInput("");
    setShowTokenForm(false);
    onTokenChange?.();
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
        OpportunityOS strictly isolates personal data per authenticated user and never displays
        mock or placeholder records.
      </p>

      <div className="mt-6 flex flex-col items-center gap-3">
        {!showTokenForm ? (
          <button
            type="button"
            onClick={() => setShowTokenForm(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700"
          >
            <KeyRound className="h-4 w-4" aria-hidden="true" />
            Connect session token
          </button>
        ) : (
          <form onSubmit={handleConnect} className="flex w-full max-w-md flex-col gap-2 sm:flex-row">
            <label htmlFor="session-jwt" className="sr-only">
              Bearer JWT session token
            </label>
            <input
              id="session-jwt"
              type="password"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="Paste Supabase JWT access token"
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-100"
            />
            <button
              type="submit"
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700"
            >
              Save
            </button>
          </form>
        )}
      </div>
    </section>
  );
}

export function SessionTokenIndicator({ onCleared }: { onCleared?: () => void }) {
  const token = getStoredAccessToken();
  if (!token) return null;

  return (
    <button
      type="button"
      onClick={() => {
        clearStoredAccessToken();
        onCleared?.();
      }}
      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900"
    >
      <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
      Disconnect token
    </button>
  );
}

"use client";

import { AlertTriangle } from "lucide-react";

export function AdminStateBanner({
  status,
  error,
}: {
  status: number | null;
  error: string;
}) {
  const isAuth = status === 401 || status === 403;
  return (
    <div
      role="alert"
      className={`rounded-xl border p-5 text-sm ${
        isAuth
          ? "border-amber-200 bg-amber-50 text-amber-900"
          : "border-red-200 bg-red-50 text-red-900"
      }`}
    >
      <div className="flex items-start gap-2">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          <p className="font-semibold">
            {isAuth
              ? "Authorized Control Center access required"
              : "Unable to load operational data"}
          </p>
          <p className="mt-1 text-xs">{error}</p>
        </div>
      </div>
    </div>
  );
}

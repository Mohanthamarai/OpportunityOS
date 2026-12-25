"use client";

import { ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";

import { isDeadlinePast } from "@/lib/api";

export function VerificationBadge({ status }: { status: string }) {
  const t = useTranslations("status");
  const normalized = status.toLowerCase();
  if (normalized === "verified") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
        <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
        {t("verified")}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium capitalize text-slate-700">
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function LifecycleBadge({
  status,
  deadlineAt,
}: {
  status: string;
  deadlineAt: string | null | undefined;
}) {
  const t = useTranslations("status");
  const normalized = status.toLowerCase();
  const past = isDeadlinePast(deadlineAt);

  if (normalized === "cancelled" || normalized === "withdrawn") {
    return (
      <span className="inline-flex items-center rounded-md bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-700">
        {normalized === "cancelled" ? t("cancelled") : t("withdrawn")}
      </span>
    );
  }

  if (normalized === "postponed") {
    return (
      <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
        {t("postponed")}
      </span>
    );
  }

  if (normalized === "closed" || normalized === "expired" || normalized === "archived" || past) {
    return (
      <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
        {past && normalized !== "closed" && normalized !== "archived"
          ? t("deadlinePassed")
          : normalized === "archived"
            ? t("archived")
            : t("closed")}
      </span>
    );
  }

  // Honest guard: if deadline is NULL, never claim it is definitively "Open".
  if (!deadlineAt && normalized === "open") {
    return (
      <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
        {t("deadlineNotSpecified")}
      </span>
    );
  }

  if (normalized === "closing_soon") {
    return (
      <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
        {t("closingSoon")}
      </span>
    );
  }

  if (normalized === "open") {
    return (
      <span className="inline-flex items-center rounded-md bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700">
        {t("open")}
      </span>
    );
  }

  return (
    <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium capitalize text-slate-600">
      {normalized.replace(/_/g, " ")}
    </span>
  );
}

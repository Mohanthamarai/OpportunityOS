import { ShieldCheck } from "lucide-react";
import { isDeadlinePast } from "@/lib/api";

export function VerificationBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  if (normalized === "verified") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
        <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
        Verified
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
  const normalized = status.toLowerCase();
  const past = isDeadlinePast(deadlineAt);

  if (normalized === "cancelled" || normalized === "withdrawn") {
    return (
      <span className="inline-flex items-center rounded-md bg-rose-50 px-2 py-0.5 text-xs font-medium capitalize text-rose-700">
        {normalized}
      </span>
    );
  }

  if (normalized === "postponed") {
    return (
      <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
        Postponed
      </span>
    );
  }

  if (normalized === "closed" || normalized === "expired" || normalized === "archived" || past) {
    return (
      <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
        {past && normalized !== "closed" && normalized !== "archived"
          ? "Deadline passed"
          : normalized === "archived"
            ? "Archived"
            : "Closed"}
      </span>
    );
  }

  // Honest guard: if deadline is NULL, never claim it is definitively "Open" unless explicitly confirmed.
  if (!deadlineAt && normalized === "open") {
    return (
      <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
        Deadline not specified
      </span>
    );
  }

  if (normalized === "closing_soon") {
    return (
      <span className="inline-flex items-center rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
        Closing soon
      </span>
    );
  }

  if (normalized === "open") {
    return (
      <span className="inline-flex items-center rounded-md bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700">
        Open
      </span>
    );
  }

  return (
    <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium capitalize text-slate-600">
      {normalized.replace(/_/g, " ")}
    </span>
  );
}

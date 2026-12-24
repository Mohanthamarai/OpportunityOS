"use client";

import { useEffect, useState } from "react";

import { adminFetch, type SystemHealth } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

const BADGE: Record<string, string> = {
  healthy: "bg-emerald-50 text-emerald-700",
  degraded: "bg-amber-50 text-amber-800",
  unavailable: "bg-red-50 text-red-700",
  unknown: "bg-slate-100 text-slate-600",
};

export default function AdminHealthPage() {
  const [data, setData] = useState<SystemHealth | null>(null);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<SystemHealth>("/api/v1/admin/system-health");
      if (res.ok) setData(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err || !data) return <AdminStateBanner status={err?.status ?? null} error={err?.error ?? "Unavailable."} />;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-slate-900">System Health</h1>
        <p className="text-xs text-slate-500">
          Live dependency probes with short timeouts. Credentials and connection strings are never exposed.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {data.components.map((c) => (
          <div key={c.component} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold capitalize text-slate-900">
                {c.component.replace("_", " ")}
              </span>
              <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${BADGE[c.status] ?? BADGE.unknown}`}>
                {c.status}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-slate-500">{c.detail}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

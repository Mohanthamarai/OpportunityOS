"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminAnalytics } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminAnalyticsPage() {
  const [data, setData] = useState<AdminAnalytics | null>(null);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AdminAnalytics>("/api/v1/admin/analytics");
      if (res.ok) setData(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err || !data) return <AdminStateBanner status={err?.status ?? null} error={err?.error ?? "Unavailable."} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Operational Analytics</h1>
        <p className="text-xs text-slate-500">
          Real backend aggregates only. No personal user data exposed.
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-sm font-semibold text-slate-900">Published by Category</h2>
          <ul className="space-y-1.5 text-xs">
            {data.by_category.map((c) => (
              <li key={c.slug} className="flex justify-between">
                <span className="text-slate-700">{c.name_en}</span>
                <span className="font-semibold text-slate-900">{c.published_count}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-sm font-semibold text-slate-900">Lifecycle Distribution</h2>
          <ul className="space-y-1.5 text-xs">
            {data.by_lifecycle.length === 0 ? (
              <li className="text-slate-400">No records yet.</li>
            ) : (
              data.by_lifecycle.map((l) => (
                <li key={l.status} className="flex justify-between">
                  <span className="capitalize text-slate-700">{l.status.replace("_", " ")}</span>
                  <span className="font-semibold text-slate-900">{l.count}</span>
                </li>
              ))
            )}
          </ul>
        </div>
      </div>
    </div>
  );
}

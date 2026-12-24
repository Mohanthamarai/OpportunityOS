"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminRun } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminRunsPage() {
  const [runs, setRuns] = useState<AdminRun[]>([]);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AdminRun[]>("/api/v1/admin/runs");
      if (res.ok) setRuns(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err) return <AdminStateBanner status={err.status} error={err.error} />;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">Ingestion Runs</h1>
      {runs.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          No ingestion runs recorded yet.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Fetched / New / Unchanged</th>
                <th className="px-4 py-2.5">Duration</th>
                <th className="px-4 py-2.5">Error</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-2.5 font-medium">{r.status}</td>
                  <td className="px-4 py-2.5">
                    {r.items_fetched} / {r.items_new} / {r.items_unchanged}
                  </td>
                  <td className="px-4 py-2.5">{r.duration_ms != null ? `${r.duration_ms} ms` : "—"}</td>
                  <td className="px-4 py-2.5 text-red-700">{r.error_code ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

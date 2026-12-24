"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminOpportunityRow } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminOpportunitiesPage() {
  const [rows, setRows] = useState<AdminOpportunityRow[]>([]);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AdminOpportunityRow[]>("/api/v1/admin/opportunities");
      if (res.ok) setRows(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err) return <AdminStateBanner status={err.status} error={err.error} />;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">Opportunity Management</h1>
      {rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          No opportunities found.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Title</th>
                <th className="px-4 py-2.5">Verification</th>
                <th className="px-4 py-2.5">Lifecycle</th>
                <th className="px-4 py-2.5">Published</th>
                <th className="px-4 py-2.5">Ver</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((o) => (
                <tr key={o.id}>
                  <td className="px-4 py-2.5 font-medium text-slate-900">{o.title}</td>
                  <td className="px-4 py-2.5">{o.verification_status}</td>
                  <td className="px-4 py-2.5">{o.lifecycle_status}</td>
                  <td className="px-4 py-2.5">{o.is_published ? "Yes" : "No"}</td>
                  <td className="px-4 py-2.5">v{o.version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

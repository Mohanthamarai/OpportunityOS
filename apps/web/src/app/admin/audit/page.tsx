"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminAuditLog } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminAuditPage() {
  const [logs, setLogs] = useState<AdminAuditLog[]>([]);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AdminAuditLog[]>("/api/v1/admin/reviews/audit-logs");
      if (res.ok) setLogs(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err) return <AdminStateBanner status={err.status} error={err.error} />;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">Audit & Security Logs</h1>
      {logs.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          No audit events recorded yet.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Action</th>
                <th className="px-4 py-2.5">Actor Role</th>
                <th className="px-4 py-2.5">Entity</th>
                <th className="px-4 py-2.5">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="px-4 py-2.5 font-medium text-slate-900">{l.action}</td>
                  <td className="px-4 py-2.5">{l.actor_type}</td>
                  <td className="px-4 py-2.5">{l.entity_type}</td>
                  <td className="px-4 py-2.5 text-slate-500">{l.created_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

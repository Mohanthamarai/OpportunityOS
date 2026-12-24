"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminSource } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminSourcesPage() {
  const [sources, setSources] = useState<AdminSource[]>([]);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    const res = await adminFetch<AdminSource[]>("/api/v1/admin/sources");
    if (res.ok) setSources(res.data);
    else setErr({ status: res.status, error: res.error });
    setLoading(false);
  }

  useEffect(() => {
    void load();
  }, []);

  async function act(id: string, action: "enable" | "disable" | "reset-circuit") {
    setMsg(null);
    const res = await adminFetch<AdminSource>(`/api/v1/admin/sources/${id}/${action}`, {
      method: "POST",
    });
    if (res.ok) {
      setMsg(`Action '${action}' succeeded.`);
      void load();
    } else {
      setMsg(`Action failed: ${res.error}`);
    }
  }

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err) return <AdminStateBanner status={err.status} error={err.error} />;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Source Operations</h1>
        <p className="text-xs text-slate-500">
          API secrets are never displayed. All outbound calls enforce permission approval and SSRF controls.
        </p>
      </div>
      {msg ? (
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
          {msg}
        </div>
      ) : null}
      {sources.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          No sources registered yet.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Source</th>
                <th className="px-4 py-2.5">Permission</th>
                <th className="px-4 py-2.5">Health / Circuit</th>
                <th className="px-4 py-2.5">Rate</th>
                <th className="px-4 py-2.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {sources.map((s) => (
                <tr key={s.id}>
                  <td className="px-4 py-2.5">
                    <div className="font-medium text-slate-900">{s.name}</div>
                    <div className="text-[11px] text-slate-400">{s.connector_key}</div>
                  </td>
                  <td className="px-4 py-2.5">
                    {s.permission_status} · {s.access_policy_approved ? "approved" : "pending"}
                  </td>
                  <td className="px-4 py-2.5">
                    {s.health_status} / {s.circuit_state}
                  </td>
                  <td className="px-4 py-2.5">{s.rate_limit_per_minute}/min</td>
                  <td className="px-4 py-2.5 space-x-2">
                    <button
                      onClick={() => void act(s.id, s.is_enabled ? "disable" : "enable")}
                      className="text-brand-600 hover:underline"
                    >
                      {s.is_enabled ? "Disable" : "Enable"}
                    </button>
                    {s.circuit_state === "open" ? (
                      <button
                        onClick={() => void act(s.id, "reset-circuit")}
                        className="text-amber-700 hover:underline"
                      >
                        Reset circuit
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

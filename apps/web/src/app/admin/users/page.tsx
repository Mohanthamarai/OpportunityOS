"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminUserRow } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminUsersPage() {
  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AdminUserRow[]>("/api/v1/admin/users");
      if (res.ok) setUsers(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err) return <AdminStateBanner status={err.status} error={err.error} />;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-slate-900">User Management</h1>
        <p className="text-xs text-slate-500">
          Admin-only view. Passwords, tokens, private notes, and personal applications are never exposed.
        </p>
      </div>
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
            <tr>
              <th className="px-4 py-2.5">Email</th>
              <th className="px-4 py-2.5">Role</th>
              <th className="px-4 py-2.5">Language</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {users.length === 0 ? (
              <tr>
                <td colSpan={3} className="px-4 py-6 text-center text-slate-400">
                  No users recorded yet.
                </td>
              </tr>
            ) : (
              users.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-2.5 font-medium text-slate-900">{u.email}</td>
                  <td className="px-4 py-2.5 uppercase">{u.role}</td>
                  <td className="px-4 py-2.5">{u.preferred_language}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

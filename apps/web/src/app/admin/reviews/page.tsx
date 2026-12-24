"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AdminCandidate } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminReviewsPage() {
  const [items, setItems] = useState<AdminCandidate[]>([]);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AdminCandidate[]>("/api/v1/admin/reviews/candidates");
      if (res.ok) setItems(res.data);
      else setErr({ status: res.status, error: res.error });
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  if (err) return <AdminStateBanner status={err.status} error={err.error} />;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Review Center</h1>
        <p className="text-xs text-slate-500">
          Staged candidates awaiting human verification. AI proposals never self-verify or auto-publish.
        </p>
      </div>
      {items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
          No staged candidates pending review.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Title</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Categories</th>
                <th className="px-4 py-2.5">Source URL</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((c) => (
                <tr key={c.id}>
                  <td className="px-4 py-2.5 font-medium text-slate-900">{c.title}</td>
                  <td className="px-4 py-2.5">{c.status}</td>
                  <td className="px-4 py-2.5">{c.category_slugs_json.join(", ") || "—"}</td>
                  <td className="px-4 py-2.5">
                    <a href={c.original_url} target="_blank" rel="noopener noreferrer" className="text-brand-600 hover:underline">
                      Source
                    </a>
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

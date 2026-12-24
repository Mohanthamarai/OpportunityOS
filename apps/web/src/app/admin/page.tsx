"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

import { AdminStateBanner } from "@/components/AdminStateBanner";
import { adminFetch, type AdminOverview } from "@/lib/adminApi";

function MetricCard({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <p className="text-xs font-medium text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-bold text-slate-900">{value}</p>
      {sub ? <p className="mt-0.5 text-[11px] text-slate-400">{sub}</p> : null}
    </div>
  );
}

export default function AdminOverviewPage() {
  const [data, setData] = useState<AdminOverview | null>(null);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setErr(null);
    const res = await adminFetch<AdminOverview>("/api/v1/admin/overview");
    if (res.ok) setData(res.data);
    else setErr({ status: res.status, error: res.error });
    setLoading(false);
  }

  useEffect(() => {
    void load();
  }, []);

  if (loading) {
    return <div className="h-48 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  }
  if (err || !data) {
    return <AdminStateBanner status={err?.status ?? null} error={err?.error ?? "No data."} />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Operational Overview</h1>
          <p className="text-xs text-slate-500">
            Live backend aggregates · candidates strictly separated from published opportunities.
          </p>
        </div>
        <button
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
          Opportunities & Verification
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <MetricCard label="Published Verified" value={data.published_opportunities} />
          <MetricCard label="Candidates Pending" value={data.candidates_pending_review} />
          <MetricCard label="Duplicate Suspects" value={data.candidates_duplicate_suspect} />
          <MetricCard label="Unresolved Conflicts" value={data.unresolved_source_conflicts} />
        </div>
      </section>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
          Discovery & Sources
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <MetricCard
            label="Registered Sources"
            value={data.total_sources}
            sub={`${data.enabled_sources} enabled`}
          />
          <MetricCard label="Open Circuits" value={data.open_circuits} />
          <MetricCard label="Runs Succeeded" value={data.recent_runs_succeeded} />
          <MetricCard label="Runs Failed" value={data.recent_runs_failed} />
        </div>
      </section>

      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
          AI Operations & Platform
        </h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <MetricCard
            label="AI Runs"
            value={data.ai_runs_total}
            sub={`${data.ai_runs_succeeded} ok · ${data.ai_runs_failed} failed`}
          />
          <MetricCard
            label="Estimated AI Cost"
            value={data.ai_estimated_cost_usd ? `$${data.ai_estimated_cost_usd}` : "Unavailable"}
            sub="Only shown when pricing is configured"
          />
          <MetricCard label="Registered Users" value={data.registered_users} />
          <MetricCard label="Active Saved / Tracked" value={data.active_saved_or_tracked} />
        </div>
      </section>

      <div className="flex flex-wrap gap-2 text-xs">
        <Link href="/admin/reviews" className="rounded-lg bg-brand-600 px-3 py-1.5 font-medium text-white hover:bg-brand-700">
          Open Review Center
        </Link>
        <Link href="/admin/sources" className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50">
          Manage Sources
        </Link>
        <Link href="/admin/health" className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50">
          System Health
        </Link>
      </div>
    </div>
  );
}

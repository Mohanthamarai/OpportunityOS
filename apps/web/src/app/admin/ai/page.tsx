"use client";

import { useEffect, useState } from "react";

import { adminFetch, type AIOverview } from "@/lib/adminApi";
import { AdminStateBanner } from "@/components/AdminStateBanner";

export default function AdminAIOperationsPage() {
  const [data, setData] = useState<AIOverview | null>(null);
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void (async () => {
      const res = await adminFetch<AIOverview>("/api/v1/admin/ai/overview");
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
        <h1 className="text-xl font-bold text-slate-900">AI Operations</h1>
        <p className="text-xs text-slate-500">
          Provider telemetry only. API keys are never exposed, and confidence is never treated as verification.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
          <p className="text-slate-500">Configured Provider</p>
          <p className="mt-1 text-base font-semibold text-slate-900">{data.configured_provider}</p>
          <p className="mt-0.5 text-slate-400">
            API key: {data.api_key_configured ? "configured" : "not set"}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
          <p className="text-slate-500">Extraction Runs</p>
          <p className="mt-1 text-base font-semibold text-slate-900">{data.runs_total}</p>
          <p className="mt-0.5 text-slate-400">
            {data.runs_succeeded} succeeded · {data.runs_failed} failed
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
          <p className="text-slate-500">Estimated Cost</p>
          <p className="mt-1 text-base font-semibold text-slate-900">
            {data.estimated_cost_usd ? `$${data.estimated_cost_usd}` : "Unavailable"}
          </p>
          <p className="mt-0.5 text-slate-400">
            Pricing configured: {data.pricing_configured ? "yes" : "no"}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
          <p className="text-slate-500">Evidence Matched</p>
          <p className="mt-1 text-base font-semibold text-emerald-700">{data.evidence_matched_count}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
          <p className="text-slate-500">Fabricated Quotes Rejected</p>
          <p className="mt-1 text-base font-semibold text-red-700">{data.evidence_fabricated_rejected_count}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
          <p className="text-slate-500">Uncertain Classifications</p>
          <p className="mt-1 text-base font-semibold text-amber-700">{data.classifications_uncertain_count}</p>
        </div>
      </div>
    </div>
  );
}

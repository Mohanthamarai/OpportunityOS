"use client";

import { useEffect, useState } from "react";
import { ExternalLink, ShieldCheck } from "lucide-react";

import { AdminStateBanner } from "@/components/AdminStateBanner";
import { adminFetch } from "@/lib/adminApi";

interface OrganizerAccount {
  id: string;
  organization_name: string;
  official_domain: string | null;
  identity_status: "unverified" | "domain_verified" | "manually_verified" | "suspended";
  verified_at: string | null;
  verification_note: string | null;
}

interface OrganizerSubmission {
  id: string;
  organizer_account_id: string;
  title: string;
  summary: string | null;
  official_url: string;
  canonical_url: string;
  application_url: string | null;
  category_slugs_json: string[];
  source_language_tag: string | null;
  country_code: string | null;
  original_deadline_text: string | null;
  payload_hash: string;
  status: string;
  converted_candidate_id: string | null;
  reviewer_note: string | null;
  created_at: string;
}

const IDENTITY_BADGE: Record<string, string> = {
  unverified: "bg-slate-100 text-slate-700",
  domain_verified: "bg-blue-50 text-blue-700",
  manually_verified: "bg-emerald-50 text-emerald-700",
  suspended: "bg-rose-50 text-rose-700",
};

export default function AdminOrganizersPage() {
  const [accounts, setAccounts] = useState<OrganizerAccount[]>([]);
  const [submissions, setSubmissions] = useState<OrganizerSubmission[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [err, setErr] = useState<{ status: number | null; error: string } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setErr(null);
    const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : "";
    const [acctRes, subRes] = await Promise.all([
      adminFetch<OrganizerAccount[]>("/api/v1/admin/organizers/accounts"),
      adminFetch<OrganizerSubmission[]>(`/api/v1/admin/organizers/submissions${qs}`),
    ]);
    if (!acctRes.ok) {
      setErr({ status: acctRes.status, error: acctRes.error });
    } else if (!subRes.ok) {
      setErr({ status: subRes.status, error: subRes.error });
    } else {
      setAccounts(acctRes.data);
      setSubmissions(subRes.data);
    }
    setLoading(false);
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter]);

  async function convertSubmission(id: string) {
    setMsg(null);
    const res = await adminFetch<OrganizerSubmission>(
      `/api/v1/admin/organizers/submissions/${id}/convert`,
      { method: "POST" },
    );
    if (res.ok) {
      setMsg("Converted submission to an unpublished staged candidate for verification.");
      void load();
    } else {
      setMsg(`Conversion failed: ${res.error}`);
    }
  }

  async function rejectSubmission(id: string, kind: "rejected" | "spam") {
    const reason = window.prompt(`Enter reason for marking submission as ${kind}:`);
    if (!reason || reason.trim().length < 3) return;
    setMsg(null);
    const res = await adminFetch<OrganizerSubmission>(
      `/api/v1/admin/organizers/submissions/${id}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ status: kind, reason: reason.trim() }),
      },
    );
    if (res.ok) {
      setMsg(`Submission marked as ${kind}.`);
      void load();
    } else {
      setMsg(`Action failed: ${res.error}`);
    }
  }

  async function updateIdentity(
    accountId: string,
    identityStatus: OrganizerAccount["identity_status"],
  ) {
    const note = window.prompt(
      `Enter verification note for setting identity status to '${identityStatus}':`,
    );
    if (!note || note.trim().length < 3) return;
    setMsg(null);
    const res = await adminFetch<OrganizerAccount>(
      `/api/v1/admin/organizers/${accountId}/verify`,
      {
        method: "POST",
        body: JSON.stringify({ identity_status: identityStatus, verification_note: note.trim() }),
      },
    );
    if (res.ok) {
      setMsg(
        `Organizer identity updated to '${identityStatus}'. Opportunity facts remain unverified until reviewed.`,
      );
      void load();
    } else {
      setMsg(`Identity update failed: ${res.error}`);
    }
  }

  if (loading) {
    return <div className="h-48 animate-pulse rounded-xl border border-slate-200 bg-white" />;
  }
  if (err) {
    return <AdminStateBanner status={err.status} error={err.error} />;
  }

  const accountMap = new Map(accounts.map((a) => [a.id, a]));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Organizer Submissions &amp; Identity</h1>
        <p className="text-xs text-slate-500">
          Organizer identity verification is strictly separate from opportunity fact verification.
          No submission publishes directly. Server-side RBAC governs all actions.
        </p>
      </div>

      {msg ? (
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
          {msg}
        </div>
      ) : null}

      {/* Submission Queue */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Submission Queue</h2>
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter submissions by status"
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700"
          >
            <option value="">All statuses</option>
            <option value="submitted">Submitted</option>
            <option value="under_review">Under review</option>
            <option value="converted_to_candidate">Converted to candidate</option>
            <option value="rejected">Rejected</option>
            <option value="spam">Spam</option>
          </select>
        </div>

        {submissions.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500">
            No organizer submissions found.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Submission</th>
                  <th className="px-4 py-2.5">Organizer Identity</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {submissions.map((s) => {
                  const acct = accountMap.get(s.organizer_account_id);
                  return (
                    <tr key={s.id}>
                      <td className="px-4 py-2.5">
                        <div className="font-medium text-slate-900">{s.title}</div>
                        <a
                          href={s.official_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] text-brand-600 hover:underline"
                        >
                          {s.canonical_url}
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                        <div className="text-[11px] text-slate-400">
                          Lang: {s.source_language_tag ?? "Unknown"} · Country:{" "}
                          {s.country_code ?? "Not specified"}
                        </div>
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="font-medium text-slate-800">
                          {acct?.organization_name ?? "Unknown"}
                        </div>
                        <span
                          className={`mt-1 inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            IDENTITY_BADGE[acct?.identity_status ?? "unverified"]
                          }`}
                        >
                          {acct?.identity_status.replace(/_/g, " ") ?? "unverified"}
                        </span>
                      </td>
                      <td className="px-4 py-2.5">
                        <div>{s.status.replace(/_/g, " ")}</div>
                        {s.reviewer_note ? (
                          <div className="text-[11px] text-slate-400">{s.reviewer_note}</div>
                        ) : null}
                      </td>
                      <td className="space-x-2 px-4 py-2.5 whitespace-nowrap">
                        {s.status !== "converted_to_candidate" &&
                        s.status !== "rejected" &&
                        s.status !== "spam" ? (
                          <>
                            <button
                              onClick={() => void convertSubmission(s.id)}
                              className="text-emerald-700 hover:underline"
                            >
                              Convert to candidate
                            </button>
                            <button
                              onClick={() => void rejectSubmission(s.id, "rejected")}
                              className="text-rose-700 hover:underline"
                            >
                              Reject
                            </button>
                            <button
                              onClick={() => void rejectSubmission(s.id, "spam")}
                              className="text-slate-600 hover:underline"
                            >
                              Spam
                            </button>
                          </>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Organizer Directory (Admin identity actions) */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-slate-500" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-slate-900">Organizer Directory</h2>
        </div>
        {accounts.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500">
            No organizer accounts registered yet.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Organization</th>
                  <th className="px-4 py-2.5">Domain</th>
                  <th className="px-4 py-2.5">Identity Status</th>
                  <th className="px-4 py-2.5">Admin Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {accounts.map((a) => (
                  <tr key={a.id}>
                    <td className="px-4 py-2.5 font-medium text-slate-900">
                      {a.organization_name}
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">
                      {a.official_domain ?? "Not specified"}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          IDENTITY_BADGE[a.identity_status]
                        }`}
                      >
                        {a.identity_status.replace(/_/g, " ")}
                      </span>
                    </td>
                    <td className="space-x-2 px-4 py-2.5 whitespace-nowrap">
                      <button
                        onClick={() => void updateIdentity(a.id, "manually_verified")}
                        className="text-emerald-700 hover:underline"
                      >
                        Verify
                      </button>
                      <button
                        onClick={() => void updateIdentity(a.id, "domain_verified")}
                        className="text-blue-700 hover:underline"
                      >
                        Domain verify
                      </button>
                      <button
                        onClick={() => void updateIdentity(a.id, "suspended")}
                        className="text-rose-700 hover:underline"
                      >
                        Suspend
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

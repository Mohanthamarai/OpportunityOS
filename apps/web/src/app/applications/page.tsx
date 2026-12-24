"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ClipboardList,
  History,
  Info,
  Trash2,
} from "lucide-react";

import { AuthBanner, SessionTokenIndicator } from "@/components/AuthBanner";
import {
  fetchApplicationHistory,
  fetchApplications,
  formatNullableDate,
  formatNullableDateTime,
  removeApplication,
  updateApplication,
} from "@/lib/api";
import type {
  ApplicationStatus,
  ApplicationStatusHistoryItem,
  TrackedApplication,
} from "@/lib/types";

const APPLICATION_STAGES: ApplicationStatus[] = [
  "interested",
  "saved",
  "preparing",
  "applying",
  "submitted",
  "applied",
  "shortlisted",
  "interview",
  "selected",
  "won",
  "rejected",
  "withdrawn",
  "archived",
];

export default function ApplicationsPage() {
  const [items, setItems] = useState<TrackedApplication[]>([]);
  const [stageFilter, setStageFilter] = useState<string>("all");
  const [loading, setLoading] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const [historyById, setHistoryById] = useState<Record<string, ApplicationStatusHistoryItem[]>>({});
  const [openHistoryId, setOpenHistoryId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAuthRequired(false);

    const res = await fetchApplications();
    if (!res.ok) {
      if (res.status === 401) {
        setAuthRequired(true);
      } else {
        setError(res.error);
      }
      setLoading(false);
      return;
    }
    setItems(Array.isArray(res.data) ? res.data : []);
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleUpdate = async (
    id: string,
    patch: {
      track_status?: ApplicationStatus;
      personal_note?: string | null;
      personal_deadline_at?: string | null;
    },
  ) => {
    setError(null);
    setFeedback(null);
    const res = await updateApplication(id, patch);
    if (!res.ok) {
      if (res.status === 401) setAuthRequired(true);
      else setError(res.error);
      return;
    }
    setItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...res.data } : it)));
    setFeedback("Application tracker updated.");
    if (openHistoryId === id) {
      const hRes = await fetchApplicationHistory(id);
      if (hRes.ok) {
        setHistoryById((prev) => ({ ...prev, [id]: hRes.data }));
      }
    }
  };

  const handleRemove = async (id: string) => {
    setError(null);
    setFeedback(null);
    const res = await removeApplication(id);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setItems((prev) => prev.filter((it) => it.id !== id));
    setFeedback("Application removed from active tracker (history preserved).");
  };

  const toggleHistory = async (id: string) => {
    if (openHistoryId === id) {
      setOpenHistoryId(null);
      return;
    }
    setOpenHistoryId(id);
    const res = await fetchApplicationHistory(id);
    if (res.ok) {
      setHistoryById((prev) => ({ ...prev, [id]: Array.isArray(res.data) ? res.data : [] }));
    } else {
      setError(res.error);
    }
  };

  if (loading) {
    return (
      <div className="space-y-4" role="status" aria-live="polite">
        <div className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-48 animate-pulse rounded-2xl border border-slate-200 bg-white" />
      </div>
    );
  }

  if (authRequired) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">My Applications</h1>
        <AuthBanner
          title="Sign in to view your application tracker"
          message="Your tracked stages, personal deadlines, notes, and status history are strictly private."
          onTokenChange={() => void loadData()}
        />
      </div>
    );
  }

  const filtered =
    stageFilter === "all" ? items : items.filter((item) => item.track_status === stageFilter);

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900">
            <ClipboardList className="h-6 w-6 text-brand-600" aria-hidden="true" />
            My Applications
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Track personal progress, notes, deadlines, and status history across opportunities.
          </p>
        </div>
        <SessionTokenIndicator onCleared={() => void loadData()} />
      </header>

      <div className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white p-3.5 text-xs text-slate-600">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" aria-hidden="true" />
        <span>
          Tracker stages are self-reported personal records only. Marking an item &ldquo;submitted&rdquo;
          or &ldquo;applied&rdquo; does not imply external organizer confirmation.
        </span>
      </div>

      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
          <span>{error}</span>
        </div>
      ) : null}

      {feedback ? (
        <p
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-800"
        >
          {feedback}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setStageFilter("all")}
          className={`rounded-full border px-3 py-1 text-xs font-medium ${
            stageFilter === "all"
              ? "border-brand-600 bg-brand-600 text-white"
              : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
          }`}
        >
          All ({items.length})
        </button>
        {APPLICATION_STAGES.map((stage) => {
          const count = items.filter((i) => i.track_status === stage).length;
          if (count === 0 && stageFilter !== stage) return null;
          return (
            <button
              key={stage}
              type="button"
              onClick={() => setStageFilter(stage)}
              className={`rounded-full border px-3 py-1 text-xs font-medium capitalize ${
                stageFilter === stage
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {stage} ({count})
            </button>
          );
        })}
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <p className="text-sm font-medium text-slate-700">
            No tracked applications in this view yet.
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Open any verified opportunity and click &ldquo;Track application&rdquo; to add it here.
          </p>
          <Link
            href="/"
            className="mt-4 inline-flex rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-700"
          >
            Discover opportunities
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {filtered.map((app) => {
            const title = app.opportunity?.title ?? app.title ?? "Tracked opportunity";
            const slug = app.opportunity?.canonical_slug ?? app.canonical_slug;
            const officialDeadline = app.opportunity?.deadline_at ?? app.deadline_at ?? null;
            const history = historyById[app.id] ?? [];

            return (
              <article
                key={app.id}
                className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
              >
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <div className="space-y-1">
                    <h2 className="text-base font-semibold text-slate-900">
                      {slug ? (
                        <Link
                          href={`/opportunities/${encodeURIComponent(slug)}`}
                          className="hover:text-brand-700 hover:underline"
                        >
                          {title}
                        </Link>
                      ) : (
                        title
                      )}
                    </h2>
                    <p className="text-xs text-slate-500">
                      Organizer: {app.opportunity?.organization_name ?? app.organization_name ?? "Not specified"} · Official deadline:{" "}
                      {formatNullableDate(officialDeadline)}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <label htmlFor={`stage-${app.id}`} className="sr-only">
                      Stage for {title}
                    </label>
                    <select
                      id={`stage-${app.id}`}
                      value={app.track_status}
                      onChange={(e) =>
                        void handleUpdate(app.id, {
                          track_status: e.target.value as ApplicationStatus,
                        })
                      }
                      className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium capitalize text-slate-800 outline-none focus:border-brand-600"
                    >
                      {APPLICATION_STAGES.map((st) => (
                        <option key={st} value={st} className="capitalize">
                          {st}
                        </option>
                      ))}
                    </select>

                    <button
                      type="button"
                      onClick={() => void toggleHistory(app.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <History className="h-3.5 w-3.5" aria-hidden="true" />
                      History
                    </button>

                    <button
                      type="button"
                      onClick={() => void handleRemove(app.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Remove
                    </button>
                  </div>
                </div>

                <div className="mt-4 grid gap-3 border-t border-slate-100 pt-4 md:grid-cols-2">
                  <div>
                    <label
                      htmlFor={`deadline-${app.id}`}
                      className="mb-1 block text-xs font-medium text-slate-600"
                    >
                      Personal deadline
                    </label>
                    <input
                      id={`deadline-${app.id}`}
                      type="date"
                      defaultValue={app.personal_deadline_at ? app.personal_deadline_at.slice(0, 10) : ""}
                      onBlur={(e) => {
                        const val = e.target.value;
                        void handleUpdate(app.id, {
                          personal_deadline_at: val ? `${val}T23:59:59Z` : null,
                        });
                      }}
                      className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs outline-none focus:border-brand-600"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor={`notes-${app.id}`}
                      className="mb-1 block text-xs font-medium text-slate-600"
                    >
                      Personal notes
                    </label>
                    <input
                      id={`notes-${app.id}`}
                      type="text"
                      defaultValue={app.personal_note ?? ""}
                      placeholder="Add draft link, mentor feedback, or next step..."
                      onBlur={(e) => {
                        if (e.target.value !== (app.personal_note ?? "")) {
                          void handleUpdate(app.id, { personal_note: e.target.value || null });
                        }
                      }}
                      className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs outline-none focus:border-brand-600"
                    />
                  </div>
                </div>

                {openHistoryId === app.id ? (
                  <div className="mt-4 rounded-lg bg-slate-50 p-3">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Status transition history
                    </h3>
                    {history.length === 0 ? (
                      <p className="mt-2 text-xs text-slate-500">No transitions recorded yet.</p>
                    ) : (
                      <ul className="mt-2 space-y-1.5 text-xs text-slate-700">
                        {history.map((h) => (
                          <li key={h.id} className="flex flex-wrap items-center gap-2">
                            <span className="font-medium capitalize">
                              {h.from_status ? `${h.from_status} → ` : ""}
                              {h.to_status}
                            </span>
                            <span className="text-slate-400">·</span>
                            <span className="text-slate-500">
                              {formatNullableDateTime(h.created_at)}
                            </span>
                            {h.note ? <span className="italic text-slate-600">({h.note})</span> : null}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

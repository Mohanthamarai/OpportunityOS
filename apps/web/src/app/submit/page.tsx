"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Clock, ExternalLink, Info, XCircle } from "lucide-react";

import { clearLegacyStoredToken, getApiBase } from "@/lib/api";
import { AuthBanner } from "@/components/AuthBanner";
import type { Category } from "@/lib/types";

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
  updated_at: string;
}

const STATUS_META: Record<string, { label: string; className: string; help: string }> = {
  draft: {
    label: "Draft",
    className: "bg-slate-100 text-slate-700",
    help: "Saved privately before submission.",
  },
  submitted: {
    label: "Submitted",
    className: "bg-blue-50 text-blue-700",
    help: "Received as untrusted intake. Awaiting reviewer triage.",
  },
  under_review: {
    label: "Under review",
    className: "bg-amber-50 text-amber-800",
    help: "A reviewer is inspecting the source URL and details.",
  },
  converted_to_candidate: {
    label: "Staged for verification",
    className: "bg-emerald-50 text-emerald-700",
    help: "Converted to an unpublished candidate in the verification queue. Not yet publicly published.",
  },
  rejected: {
    label: "Rejected",
    className: "bg-rose-50 text-rose-700",
    help: "Not accepted for staging. See reviewer feedback if provided.",
  },
  spam: {
    label: "Flagged as spam",
    className: "bg-rose-100 text-rose-800",
    help: "Closed as spam or policy violation.",
  },
};

export default function SubmitOpportunityPage() {
  const [authenticated, setAuthenticated] = useState(false);
  const [categories, setCategories] = useState<Category[]>([]);
  const [submissions, setSubmissions] = useState<OrganizerSubmission[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [organizationName, setOrganizationName] = useState("");
  const [officialDomain, setOfficialDomain] = useState("");
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const [officialUrl, setOfficialUrl] = useState("");
  const [applicationUrl, setApplicationUrl] = useState("");
  const [selectedCategories, setSelectedCategories] = useState<string[]>([]);
  const [sourceLanguageTag, setSourceLanguageTag] = useState("");
  const [countryCode, setCountryCode] = useState("");
  const [originalDeadlineText, setOriginalDeadlineText] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState<string | null>(null);

  async function loadCategories() {
    try {
      const res = await fetch(`${getApiBase()}/api/v1/categories`, { cache: "no-store" });
      if (res.ok) {
        setCategories((await res.json()) as Category[]);
      }
    } catch {
      // ignore non-blocking category fetch error
    }
  }

  async function loadSubmissions() {
    setLoadingList(true);
    setListError(null);
    try {
      const sessRes = await fetch("/api/auth/session", {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!sessRes.ok) {
        setAuthenticated(false);
        setSubmissions([]);
        return;
      }
      const sess = (await sessRes.json()) as { authenticated?: boolean };
      if (!sess.authenticated) {
        setAuthenticated(false);
        setSubmissions([]);
        return;
      }
      setAuthenticated(true);

      const res = await fetch("/api/bff/organizer/submissions", {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (res.status === 401) {
        setAuthenticated(false);
        setListError("Your session is invalid or expired. Please sign in to view submissions.");
        setSubmissions([]);
      } else if (!res.ok) {
        setListError(`Unable to load submissions (HTTP ${res.status}).`);
      } else {
        setSubmissions((await res.json()) as OrganizerSubmission[]);
      }
    } catch {
      setListError("Unable to reach the OpportunityOS API.");
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    clearLegacyStoredToken();
    void loadCategories();
    void loadSubmissions();
  }, []);

  function toggleCategory(slug: string) {
    setSelectedCategories((prev) => {
      if (prev.includes(slug)) return prev.filter((s) => s !== slug);
      if (prev.length >= 5) return prev;
      return [...prev, slug];
    });
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!authenticated) {
      setSubmitError("Authentication is required to submit an opportunity.");
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    setSubmitSuccess(null);

    const payload: Record<string, unknown> = {
      organization_name: organizationName.trim(),
      title: title.trim(),
      official_url: officialUrl.trim(),
      category_slugs: selectedCategories,
    };
    if (officialDomain.trim()) payload.official_domain = officialDomain.trim();
    if (summary.trim()) payload.summary = summary.trim();
    if (description.trim()) payload.description = description.trim();
    if (applicationUrl.trim()) payload.application_url = applicationUrl.trim();
    if (sourceLanguageTag.trim()) payload.source_language_tag = sourceLanguageTag.trim();
    if (countryCode.trim()) payload.country_code = countryCode.trim().toUpperCase();
    if (originalDeadlineText.trim()) payload.original_deadline_text = originalDeadlineText.trim();

    try {
      const res = await fetch("/api/bff/organizer/submissions", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        let msg = `Submission failed (HTTP ${res.status}).`;
        try {
          const errBody = (await res.json()) as { detail?: unknown };
          if (typeof errBody.detail === "string") msg = errBody.detail;
          else if (Array.isArray(errBody.detail)) {
            msg = "Please review your inputs: one or more fields are invalid.";
          }
        } catch {
          // keep default message
        }
        setSubmitError(msg);
      } else {
        setSubmitSuccess(
          "Submission received for review. It is NOT yet verified or publicly published.",
        );
        setTitle("");
        setSummary("");
        setDescription("");
        setOfficialUrl("");
        setApplicationUrl("");
        setSelectedCategories([]);
        setSourceLanguageTag("");
        setCountryCode("");
        setOriginalDeadlineText("");
        await loadSubmissions();
      }
    } catch {
      setSubmitError("Network error while submitting to OpportunityOS API.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Submit an Opportunity
        </h1>
        <p className="max-w-2xl text-sm text-slate-600">
          Organizers may submit official opportunities for review. Submissions enter an untrusted
          intake queue and are never automatically verified or published.
        </p>
      </div>

      {/* Clear separation banner */}
      <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-semibold">How submission &amp; verification work</p>
          <p>
            <strong>Submitted by organizer</strong> does not mean{" "}
            <strong>Verified by OpportunityOS</strong>. Even for organizers with reviewed identity,
            every opportunity goes through duplicate checking, human fact verification, and
            controlled publication. Leave unknown optional fields blank rather than guessing.
          </p>
        </div>
      </div>

      {!authenticated ? (
        <AuthBanner
          title="Sign in to submit an opportunity"
          message="A confirmed permanent OpportunityOS account is required to submit official opportunities for review."
          allowGuest={false}
        />
      ) : (
        <form
          onSubmit={handleSubmit}
          className="space-y-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Organization name <span className="text-rose-600">*</span>
              </label>
              <input
                type="text"
                required
                minLength={2}
                maxLength={255}
                value={organizationName}
                onChange={(e) => setOrganizationName(e.target.value)}
                placeholder="e.g., Global Science Foundation"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Official domain (optional)
              </label>
              <input
                type="text"
                maxLength={255}
                value={officialDomain}
                onChange={(e) => setOfficialDomain(e.target.value)}
                placeholder="e.g., foundation.org"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Opportunity title <span className="text-rose-600">*</span>
            </label>
            <input
              type="text"
              required
              minLength={3}
              maxLength={500}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Official title as published by the organizer"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Official source URL <span className="text-rose-600">*</span>
              </label>
              <input
                type="url"
                required
                value={officialUrl}
                onChange={(e) => setOfficialUrl(e.target.value)}
                placeholder="https://example.org/opportunity"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Application URL (optional)
              </label>
              <input
                type="url"
                value={applicationUrl}
                onChange={(e) => setApplicationUrl(e.target.value)}
                placeholder="https://example.org/apply"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Short summary (optional)
            </label>
            <textarea
              rows={2}
              maxLength={2000}
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700">
              Full description (optional)
            </label>
            <textarea
              rows={4}
              maxLength={20000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          {categories.length > 0 ? (
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Relevant categories (select up to 5)
              </label>
              <div className="mt-2 flex flex-wrap gap-2">
                {categories.map((cat) => {
                  const active = selectedCategories.includes(cat.slug);
                  return (
                    <button
                      key={cat.slug}
                      type="button"
                      onClick={() => toggleCategory(cat.slug)}
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                        active
                          ? "border-brand-600 bg-brand-50 text-brand-700"
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      {cat.name_en}
                    </button>
                  );
                })}
              </div>
            </div>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Original content language (BCP 47, optional)
              </label>
              <input
                type="text"
                maxLength={35}
                value={sourceLanguageTag}
                onChange={(e) => setSourceLanguageTag(e.target.value)}
                placeholder="e.g., en, fr, ta-IN, hi-IN"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Host country code (ISO-2, optional)
              </label>
              <input
                type="text"
                maxLength={2}
                value={countryCode}
                onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                placeholder="e.g., US, IN, DE"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase focus:border-brand-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Deadline wording (optional)
              </label>
              <input
                type="text"
                maxLength={500}
                value={originalDeadlineText}
                onChange={(e) => setOriginalDeadlineText(e.target.value)}
                placeholder="e.g., Rolling or 31 Mar 2027"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
          </div>

          {submitError ? (
            <div
              role="alert"
              className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{submitError}</span>
            </div>
          ) : null}

          {submitSuccess ? (
            <div
              role="status"
              className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{submitSuccess}</span>
            </div>
          ) : null}

          <div className="flex items-center justify-end gap-3 border-t border-slate-100 pt-4">
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
            >
              {submitting ? "Submitting…" : "Submit for review"}
            </button>
          </div>
        </form>
      )}

      {/* Organizer's own submissions */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-slate-900">My Submissions</h2>
        {loadingList ? (
          <div className="h-24 animate-pulse rounded-xl border border-slate-200 bg-white" />
        ) : listError ? (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
            {listError}
          </div>
        ) : submissions.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
            {authenticated
              ? "You have not submitted any opportunities yet."
              : "Sign in to view your submitted opportunities."}
          </div>
        ) : (
          <div className="space-y-3">
            {submissions.map((sub) => {
              const meta = STATUS_META[sub.status] ?? {
                label: sub.status.replace(/_/g, " "),
                className: "bg-slate-100 text-slate-700",
                help: "",
              };
              return (
                <div
                  key={sub.id}
                  className="rounded-xl border border-slate-200 bg-white p-4 text-sm"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="font-semibold text-slate-900">{sub.title}</h3>
                      <a
                        href={sub.official_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-0.5 inline-flex items-center gap-1 text-xs text-brand-600 hover:underline"
                      >
                        {sub.official_url}
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    </div>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${meta.className}`}
                    >
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      {meta.label}
                    </span>
                  </div>
                  {meta.help ? <p className="mt-2 text-xs text-slate-500">{meta.help}</p> : null}
                  {sub.reviewer_note ? (
                    <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-700">
                      <span className="font-medium">Reviewer note:</span> {sub.reviewer_note}
                    </p>
                  ) : null}
                  <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-slate-400">
                    <span>Language: {sub.source_language_tag ?? "Not specified"}</span>
                    <span>Country: {sub.country_code ?? "Not specified"}</span>
                    <span>Deadline: {sub.original_deadline_text ?? "Not specified"}</span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

import Link from "next/link";
import {
  AlertTriangle,
  Calendar,
  ChevronLeft,
  ChevronRight,
  Globe2,
  MapPin,
  Search,
  Trophy,
} from "lucide-react";

import { LifecycleBadge, VerificationBadge } from "@/components/StatusBadge";
import {
  fetchCategories,
  fetchOpportunities,
  formatNullableDate,
  formatReward,
  isDeadlinePast,
} from "@/lib/api";
import type { OpportunitySort } from "@/lib/types";

interface HomePageProps {
  searchParams: Promise<{
    q?: string;
    category?: string;
    format?: string;
    deadline_before?: string;
    sort?: string;
    is_free?: string;
    has_funding?: string;
    offset?: string;
  }>;
}

const PAGE_SIZE = 20;
const MAX_OFFSET = 100_000;

function parseOffset(value: string | undefined): number {
  if (!value || !/^\d+$/.test(value.trim())) return 0;
  const parsed = Number(value.trim());
  if (!Number.isSafeInteger(parsed) || parsed < 0) return 0;
  return Math.min(parsed, MAX_OFFSET);
}

function buildQuery(
  base: Record<string, string | undefined>,
  overrides: Record<string, string | undefined>,
): string {
  const qs = new URLSearchParams();
  const merged = { ...base, ...overrides };
  Object.entries(merged).forEach(([k, v]) => {
    if (v && v.trim().length > 0) qs.set(k, v);
  });
  const str = qs.toString();
  return str ? `/?${str}` : "/";
}

function normalizeSort(value: string | undefined): OpportunitySort {
  if (value === "deadline" || value === "recent" || value === "relevance") return value;
  return "relevance";
}

export default async function HomePage({ searchParams }: HomePageProps) {
  const params = await searchParams;
  const sort = normalizeSort(params.sort);
  const offset = parseOffset(params.offset);
  const isFree = params.is_free === "true";
  const hasFunding = params.has_funding === "true";

  const [categoriesResult, opportunitiesResult] = await Promise.all([
    fetchCategories(),
    fetchOpportunities({
      q: params.q,
      category: params.category,
      format: params.format,
      sort,
      deadline_before: params.deadline_before,
      is_free: isFree ? true : undefined,
      has_funding: hasFunding ? true : undefined,
      limit: PAGE_SIZE,
      offset,
    }),
  ]);

  const categories = categoriesResult.ok ? categoriesResult.data : [];
  const data = opportunitiesResult.ok ? opportunitiesResult.data : null;
  const hasActiveFilters = Boolean(
    params.q ||
      params.category ||
      params.format ||
      params.deadline_before ||
      isFree ||
      hasFunding ||
      params.sort,
  );

  const currentQuery = {
    q: params.q,
    category: params.category,
    format: params.format,
    deadline_before: params.deadline_before,
    sort: params.sort,
    is_free: params.is_free,
    has_funding: params.has_funding,
  };

  return (
    <div className="space-y-8">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="max-w-3xl">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Discover verified global opportunities
          </h1>
          <p className="mt-2 text-sm text-slate-600 sm:text-base">
            Curated across 15 categories with source attribution and evidence-backed verification.
            Unknown dates, funding, or eligibility fields are marked as &ldquo;Not specified&rdquo;
            and never guessed.
          </p>
        </div>

        <form method="GET" action="/" className="mt-6 space-y-3">
          {params.category ? (
            <input type="hidden" name="category" value={params.category} />
          ) : null}

          <div className="flex flex-col gap-3 sm:flex-row">
            <div className="relative flex-1">
              <label htmlFor="discover-q" className="sr-only">
                Search opportunities
              </label>
              <Search
                className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="discover-q"
                type="search"
                name="q"
                defaultValue={params.q ?? ""}
                placeholder="Search scholarships, hackathons, fellowships, grants..."
                className="w-full rounded-lg border border-slate-300 bg-white py-2.5 pl-9 pr-3 text-sm outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-100"
              />
            </div>
            <button
              type="submit"
              className="rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-brand-700"
            >
              Search
            </button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div>
              <label htmlFor="filter-format" className="mb-1 block text-xs font-medium text-slate-600">
                Format
              </label>
              <select
                id="filter-format"
                name="format"
                defaultValue={params.format ?? ""}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-600"
              >
                <option value="">All formats</option>
                <option value="online">Online</option>
                <option value="in_person">In person</option>
                <option value="hybrid">Hybrid</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="filter-deadline"
                className="mb-1 block text-xs font-medium text-slate-600"
              >
                Deadline before
              </label>
              <input
                id="filter-deadline"
                type="date"
                name="deadline_before"
                defaultValue={params.deadline_before ?? ""}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-600"
              />
            </div>

            <div>
              <label htmlFor="filter-sort" className="mb-1 block text-xs font-medium text-slate-600">
                Sort by
              </label>
              <select
                id="filter-sort"
                name="sort"
                defaultValue={sort}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-600"
              >
                <option value="relevance">Relevance</option>
                <option value="deadline">Soonest deadline</option>
                <option value="recent">Most recent</option>
              </select>
            </div>

            <div className="flex items-end gap-4 pb-2 lg:col-span-2">
              <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  name="is_free"
                  value="true"
                  defaultChecked={isFree}
                  className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-600"
                />
                Free to apply
              </label>
              <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  name="has_funding"
                  value="true"
                  defaultChecked={hasFunding}
                  className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-600"
                />
                Has funding/prize
              </label>
              {hasActiveFilters ? (
                <Link
                  href="/"
                  className="ml-auto text-xs font-medium text-brand-600 hover:underline"
                >
                  Reset
                </Link>
              ) : null}
            </div>
          </div>
        </form>
      </section>

      <section aria-labelledby="categories-heading">
        <div className="mb-3 flex items-center justify-between">
          <h2
            id="categories-heading"
            className="text-xs font-semibold uppercase tracking-wide text-slate-500"
          >
            Categories (15 canonical tracks)
          </h2>
          <div className="flex items-center gap-3 text-xs">
            {params.category ? (
              <Link
                href={buildQuery(currentQuery, { category: undefined, offset: undefined })}
                className="font-medium text-brand-600 hover:underline"
              >
                Clear category
              </Link>
            ) : null}
            <Link href="/categories" className="font-medium text-slate-600 hover:text-slate-900">
              View all categories →
            </Link>
          </div>
        </div>

        {!categoriesResult.ok ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Failed to load categories: {categoriesResult.error}</span>
          </div>
        ) : categories.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-3 text-xs text-slate-500">
            No active categories returned by the API yet. Seed the 15 canonical categories to enable
            category browsing.
          </p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {categories.map((cat) => {
              const active = params.category === cat.slug;
              return (
                <Link
                  key={cat.slug}
                  href={buildQuery(currentQuery, {
                    category: active ? undefined : cat.slug,
                    offset: undefined,
                  })}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? "border-brand-600 bg-brand-600 text-white"
                      : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
                  }`}
                >
                  <span>{cat.name_en}</span>
                  <span className={active ? "text-brand-100" : "text-slate-400"}>
                    {cat.published_count}
                  </span>
                </Link>
              );
            })}
          </div>
        )}
      </section>

      <section aria-labelledby="results-heading" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="results-heading" className="text-lg font-semibold text-slate-900">
            {data ? `Verified opportunities (${data.total})` : "Verified opportunities"}
          </h2>
          {data && data.total > 0 && data.items.length > 0 ? (
            <p className="text-xs text-slate-500">
              Showing {offset + 1}–{Math.min(offset + data.items.length, data.total)} of {data.total}
            </p>
          ) : null}
        </div>

        {!opportunitiesResult.ok ? (
          <div
            role="alert"
            className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-rose-900"
          >
            <AlertTriangle className="mx-auto h-6 w-6 text-rose-600" aria-hidden="true" />
            <p className="mt-2 text-sm font-semibold">Unable to load opportunities</p>
            <p className="mt-1 text-xs text-rose-700">{opportunitiesResult.error}</p>
          </div>
        ) : data && data.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
            <p className="text-sm font-medium text-slate-700">
              {data.total > 0 && offset >= data.total
                ? "You have reached beyond the last page of results."
                : "No published verified opportunities match your filters."}
            </p>
            <p className="mt-1 text-xs text-slate-500">
              OpportunityOS only displays records that pass verification and source provenance
              checks.
            </p>
            {data.total > 0 && offset >= data.total ? (
              <Link
                href={buildQuery(currentQuery, { offset: undefined })}
                className="mt-4 inline-flex rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Back to first page
              </Link>
            ) : hasActiveFilters ? (
              <Link
                href="/"
                className="mt-4 inline-flex rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Clear all filters
              </Link>
            ) : null}
          </div>
        ) : data ? (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              {data.items.map((opp) => {
                const past = isDeadlinePast(opp.deadline_at);
                const rewardText = formatReward(
                  opp.reward_summary,
                  opp.reward_amount,
                  opp.reward_currency,
                );
                return (
                  <Link
                    key={opp.id}
                    href={`/opportunities/${encodeURIComponent(opp.canonical_slug)}`}
                    className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 transition hover:border-brand-600 hover:shadow-sm"
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                          {opp.category_name}
                        </span>
                        <VerificationBadge status={opp.verification_status} />
                        <LifecycleBadge
                          status={opp.lifecycle_status}
                          deadlineAt={opp.deadline_at}
                        />
                      </div>

                      <h3 className="mt-3 text-base font-semibold leading-snug text-slate-900">
                        {opp.title}
                      </h3>
                      <p className="mt-1 text-xs text-slate-500">
                        Organizer: {opp.organization_name ?? "Not specified"}
                      </p>
                      {opp.summary ? (
                        <p className="mt-2 line-clamp-2 text-sm text-slate-600">{opp.summary}</p>
                      ) : (
                        <p className="mt-2 text-xs italic text-slate-400">
                          Summary not specified by source.
                        </p>
                      )}
                    </div>

                    <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 border-t border-slate-100 pt-3 text-xs text-slate-600">
                      <div className="flex items-center gap-1.5">
                        <Calendar className="h-3.5 w-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                        <span className={past ? "text-rose-700 font-medium" : ""}>
                          {opp.deadline_at ? formatNullableDate(opp.deadline_at) : "Not specified"}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Globe2 className="h-3.5 w-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                        <span>
                          {opp.is_global
                            ? "Global"
                            : opp.country_code
                              ? opp.country_code
                              : "Not specified"}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <MapPin className="h-3.5 w-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                        <span className="capitalize">
                          {opp.format ? opp.format.replace("_", " ") : "Not specified"}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Trophy className="h-3.5 w-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                        <span className="truncate">{rewardText}</span>
                      </div>
                    </dl>
                  </Link>
                );
              })}
            </div>

            {data.total > PAGE_SIZE ? (
              <nav
                aria-label="Pagination"
                className="flex items-center justify-between border-t border-slate-200 pt-4"
              >
                {offset > 0 ? (
                  <Link
                    href={buildQuery(currentQuery, {
                      offset: offset - PAGE_SIZE > 0 ? String(offset - PAGE_SIZE) : undefined,
                    })}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                    Previous
                  </Link>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-400">
                    <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                    Previous
                  </span>
                )}

                {offset + data.items.length < data.total ? (
                  <Link
                    href={buildQuery(currentQuery, { offset: String(offset + PAGE_SIZE) })}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Next
                    <ChevronRight className="h-4 w-4" aria-hidden="true" />
                  </Link>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-400">
                    Next
                    <ChevronRight className="h-4 w-4" aria-hidden="true" />
                  </span>
                )}
              </nav>
            ) : null}
          </>
        ) : null}
      </section>
    </div>
  );
}

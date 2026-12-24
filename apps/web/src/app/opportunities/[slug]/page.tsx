import Link from "next/link";
import { notFound } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  Building2,
  Calendar,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  Info,
  MapPin,
  ShieldCheck,
  Trophy,
} from "lucide-react";

import { OpportunityActions } from "@/components/OpportunityActions";
import { LifecycleBadge, VerificationBadge } from "@/components/StatusBadge";
import {
  fetchOpportunityBySlug,
  formatNullableDate,
  formatNullableDateTime,
  formatReward,
  isDeadlinePast,
} from "@/lib/api";

interface DetailPageProps {
  params: Promise<{ slug: string }>;
}

function SectionCard({
  id,
  number,
  title,
  icon: Icon,
  children,
}: {
  id: string;
  number: string;
  title: string;
  icon?: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
}) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-heading`}
      className="rounded-xl border border-slate-200 bg-white p-5 sm:p-6"
    >
      <div className="mb-3 flex items-center gap-2 border-b border-slate-100 pb-3">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-slate-100 text-xs font-semibold text-slate-600">
          {number}
        </span>
        {Icon ? <Icon className="h-4 w-4 text-slate-500" aria-hidden="true" /> : null}
        <h2 id={`${id}-heading`} className="text-base font-semibold text-slate-900">
          {title}
        </h2>
      </div>
      {children}
    </section>
  );
}

export default async function OpportunityDetailPage({ params }: DetailPageProps) {
  const { slug } = await params;
  const result = await fetchOpportunityBySlug(slug);

  if (!result.ok) {
    return (
      <div className="space-y-4">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Back to discovery
        </Link>
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-rose-900"
        >
          <p className="text-sm font-semibold">Unable to load opportunity</p>
          <p className="mt-1 text-xs text-rose-700">{result.error}</p>
        </div>
      </div>
    );
  }

  const opp = result.data;
  if (!opp) {
    notFound();
  }

  const normalizedLifecycle = opp.lifecycle_status.toLowerCase();
  const deadlinePassed = isDeadlinePast(opp.deadline_at);
  const showWarningBanner =
    deadlinePassed ||
    ["expired", "closed", "postponed", "cancelled", "withdrawn", "archived"].includes(
      normalizedLifecycle,
    );

  const rewardText = formatReward(opp.reward_summary, opp.reward_amount, opp.reward_currency);
  const parsedFee = opp.fee_amount !== null && opp.fee_amount !== undefined ? Number(opp.fee_amount) : null;
  const feeText =
    parsedFee !== null && !Number.isNaN(parsedFee)
      ? parsedFee === 0
        ? "Free (0)"
        : `${opp.fee_currency ? `${opp.fee_currency} ` : ""}${opp.fee_amount}`
      : opp.fee_summary
        ? opp.fee_summary
        : opp.is_free === true
          ? "Free to apply (no application fee reported)"
          : opp.is_free === false
            ? "Fee applies (check official site for exact amount)"
            : "Not specified";

  const includedCountries = opp.eligible_countries_included ?? [];
  const excludedCountries = opp.eligible_countries_excluded ?? [];

  const requiredDocs = Array.isArray(opp.required_documents)
    ? opp.required_documents
    : opp.required_documents
      ? [opp.required_documents]
      : [];

  const latestSourceSeen =
    opp.sources.length > 0
      ? opp.sources.reduce((latest, s) => (s.last_seen_at > latest ? s.last_seen_at : latest), opp.sources[0].last_seen_at)
      : null;

  return (
    <div className="space-y-6">
      <Link
        href="/"
        className="inline-flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to discovery
      </Link>

      {/* Honest status banners for non-open / expired / postponed / cancelled / withdrawn states */}
      {showWarningBanner ? (
        <div
          role="alert"
          className={`flex items-start gap-3 rounded-xl border p-4 text-sm ${
            ["cancelled", "withdrawn"].includes(normalizedLifecycle)
              ? "border-rose-200 bg-rose-50 text-rose-900"
              : normalizedLifecycle === "postponed"
                ? "border-amber-200 bg-amber-50 text-amber-900"
                : "border-slate-300 bg-slate-100 text-slate-800"
          }`}
        >
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
          <div>
            <p className="font-semibold capitalize">
              {normalizedLifecycle === "cancelled"
                ? "This opportunity has been cancelled"
                : normalizedLifecycle === "withdrawn"
                  ? "This opportunity has been withdrawn"
                  : normalizedLifecycle === "postponed"
                    ? "This opportunity has been postponed"
                    : deadlinePassed
                      ? "The listed deadline has passed"
                      : `This opportunity is currently ${normalizedLifecycle.replace("_", " ")}`}
            </p>
            <p className="mt-1 text-xs opacity-90">
              Verify directly with the official organizer before preparing or submitting an
              application. OpportunityOS preserves historical verified records for reference.
            </p>
          </div>
        </div>
      ) : null}

      {/* Header card */}
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href={`/?category=${encodeURIComponent(opp.category_slug)}`}
            className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
          >
            {opp.category_name}
          </Link>
          <VerificationBadge status={opp.verification_status} />
          <LifecycleBadge status={opp.lifecycle_status} deadlineAt={opp.deadline_at} />
          <span className="rounded-md border border-slate-200 px-2 py-0.5 text-xs uppercase text-slate-600">
            {opp.language_code}
          </span>
        </div>

        <h1 className="mt-4 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
          {opp.title}
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Hosted by{" "}
          <span className="font-medium text-slate-900">
            {opp.organization?.name ?? opp.organization_name ?? "Not specified"}
          </span>
        </p>

        <div className="mt-6 flex flex-col gap-4 border-t border-slate-100 pt-5 sm:flex-row sm:items-center sm:justify-between">
          <OpportunityActions opportunityId={opp.id} applicationUrl={opp.application_url} />
          <div className="text-xs text-slate-500">
            Deadline:{" "}
            <span className={`font-medium ${deadlinePassed ? "text-rose-700" : "text-slate-900"}`}>
              {formatNullableDate(opp.deadline_at)}
            </span>
          </div>
        </div>
      </header>

      {/* 12 Complete Sections */}
      <div className="grid gap-5">
        {/* 1. Overview */}
        <SectionCard id="overview" number="1" title="Overview" icon={Info}>
          {opp.summary ? (
            <p className="text-sm font-medium text-slate-800">{opp.summary}</p>
          ) : null}
          {opp.description ? (
            <p className="mt-3 whitespace-pre-line text-sm leading-relaxed text-slate-700">
              {opp.description}
            </p>
          ) : !opp.summary ? (
            <p className="text-sm text-slate-500">Not specified by the original source.</p>
          ) : null}
        </SectionCard>

        {/* 2. Eligibility */}
        <SectionCard id="eligibility" number="2" title="Eligibility" icon={CheckCircle2}>
          <p className="whitespace-pre-line text-sm leading-relaxed text-slate-700">
            {opp.eligibility_summary ??
              "Not specified. Confirm eligibility requirements directly on the official organizer page."}
          </p>
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
            <div className="rounded-lg bg-slate-50 p-3">
              <dt className="text-xs font-medium uppercase text-slate-500">
                Eligible applicant countries
              </dt>
              <dd className="mt-1 font-medium text-slate-900">
                {opp.is_global
                  ? "Global (unless excluded)"
                  : includedCountries.length > 0
                    ? includedCountries.join(", ")
                    : "Not specified"}
              </dd>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <dt className="text-xs font-medium uppercase text-slate-500">
                Excluded applicant countries
              </dt>
              <dd className="mt-1 font-medium text-slate-900">
                {excludedCountries.length > 0 ? excludedCountries.join(", ") : "None listed"}
              </dd>
            </div>
          </dl>
        </SectionCard>

        {/* 3. Important dates */}
        <SectionCard id="dates" number="3" title="Important dates" icon={Calendar}>
          <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3">
              <dt className="text-xs font-medium uppercase text-slate-500">Application deadline</dt>
              <dd className={`mt-1 font-medium ${deadlinePassed ? "text-rose-700" : "text-slate-900"}`}>
                {opp.deadline_at
                  ? formatNullableDateTime(opp.deadline_at)
                  : opp.original_deadline_text ?? "Not specified"}
              </dd>
              {opp.deadline_at && opp.original_deadline_text ? (
                <p className="mt-1 text-xs text-slate-500">
                  Source wording: {opp.original_deadline_text}
                </p>
              ) : null}
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <dt className="text-xs font-medium uppercase text-slate-500">Starts at</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {formatNullableDateTime(opp.starts_at)}
              </dd>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <dt className="text-xs font-medium uppercase text-slate-500">Ends at</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {formatNullableDateTime(opp.ends_at)}
              </dd>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <dt className="text-xs font-medium uppercase text-slate-500">Timezone hint</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {opp.timezone_hint ?? "Not specified"}
              </dd>
            </div>
          </dl>
        </SectionCard>

        {/* 4. Fees & 5. Prizes/grants/stipends/benefits */}
        <div className="grid gap-5 md:grid-cols-2">
          <SectionCard id="fees" number="4" title="Fees">
            <p className="text-sm text-slate-700">{feeText}</p>
          </SectionCard>

          <SectionCard
            id="benefits"
            number="5"
            title="Prizes, grants, stipends & benefits"
            icon={Trophy}
          >
            <p className="text-sm text-slate-700">{rewardText}</p>
            {opp.reward_amount ? (
              <p className="mt-1 text-xs text-slate-500">
                Listed amount: {opp.reward_currency ?? ""} {opp.reward_amount}
              </p>
            ) : null}
          </SectionCard>
        </div>

        {/* 6. Location & format */}
        <SectionCard id="location" number="6" title="Location & format" icon={MapPin}>
          <dl className="grid gap-4 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Format</dt>
              <dd className="mt-1 font-medium capitalize text-slate-900">
                {opp.format ? opp.format.replace("_", " ") : "Not specified"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Geographic scope</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {opp.is_global
                  ? "Global"
                  : opp.region ?? opp.country_code ?? "Not specified"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">City / Country</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {[opp.city, opp.country_code].filter(Boolean).join(", ") || "Not specified"}
              </dd>
            </div>
          </dl>
        </SectionCard>

        {/* 7. Application process & 8. Required documents */}
        <div className="grid gap-5 md:grid-cols-2">
          <SectionCard id="process" number="7" title="Application process" icon={FileText}>
            <p className="whitespace-pre-line text-sm text-slate-700">
              {opp.application_process ??
                "Not specified. Follow the instructions on the official application page linked below."}
            </p>
          </SectionCard>

          <SectionCard id="documents" number="8" title="Required documents" icon={FileText}>
            {requiredDocs.length > 0 ? (
              <ul className="list-inside list-disc space-y-1 text-sm text-slate-700">
                {requiredDocs.map((doc, idx) => (
                  <li key={idx}>{doc}</li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-slate-700">
                Not specified. Confirm required submission materials on the official page.
              </p>
            )}
          </SectionCard>
        </div>

        {/* 9. Organizer info */}
        <SectionCard id="organizer" number="9" title="Organizer information" icon={Building2}>
          <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Name</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {opp.organization?.name ?? opp.organization_name ?? "Not specified"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Country</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {opp.organization?.country_code ?? "Not specified"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Trust tier</dt>
              <dd className="mt-1 font-medium capitalize text-slate-900">
                {opp.organization?.trust_tier
                  ? opp.organization.trust_tier.replace(/_/g, " ")
                  : "Not specified"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Website</dt>
              <dd className="mt-1">
                {opp.organization?.website_url ? (
                  <a
                    href={opp.organization.website_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-medium text-brand-600 hover:underline"
                  >
                    Visit website
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  </a>
                ) : (
                  <span className="text-slate-900">Not specified</span>
                )}
              </dd>
            </div>
          </dl>
        </SectionCard>

        {/* 10. Official application link clearly separated from informational source */}
        <SectionCard id="links" number="10" title="Official application & informational links" icon={ExternalLink}>
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-brand-100 bg-brand-50/50 p-4">
              <p className="text-xs font-semibold uppercase tracking-wide text-brand-700">
                Official application portal
              </p>
              <p className="mt-1 text-xs text-slate-600">
                Use this link to submit your application directly to the organizer.
              </p>
              {opp.application_url ? (
                <a
                  href={opp.application_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-3 inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700"
                >
                  Open official application link
                  <ExternalLink className="h-4 w-4" aria-hidden="true" />
                </a>
              ) : (
                <p className="mt-3 text-sm font-medium text-slate-600">Not specified</p>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Informational / announcement source
              </p>
              <p className="mt-1 text-xs text-slate-600">
                Reference page where details were published and verified.
              </p>
              {opp.official_url ? (
                <a
                  href={opp.official_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-3 inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  View informational source
                  <ExternalLink className="h-4 w-4" aria-hidden="true" />
                </a>
              ) : (
                <p className="mt-3 text-sm font-medium text-slate-600">Not specified</p>
              )}
            </div>
          </div>
        </SectionCard>

        {/* 11. Verification & source attribution */}
        <SectionCard id="verification" number="11" title="Verification & source attribution" icon={ShieldCheck}>
          <dl className="mb-4 grid gap-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Verification status</dt>
              <dd className="mt-1">
                <VerificationBadge status={opp.verification_status} />
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Confidence score</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {opp.confidence_score ?? "Not specified"}
              </dd>
            </div>
          </dl>

          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Recorded source URLs
          </h3>
          {opp.sources.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">No source links recorded.</p>
          ) : (
            <ul className="mt-2 space-y-2 text-sm">
              {opp.sources.map((src) => (
                <li
                  key={src.original_url}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3"
                >
                  <a
                    href={src.original_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="truncate text-brand-600 hover:underline"
                  >
                    {src.original_url}
                  </a>
                  <span className="text-xs text-slate-500">
                    {src.is_primary ? "Primary · " : ""}Last seen{" "}
                    {formatNullableDate(src.last_seen_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}

          {opp.evidences.length > 0 ? (
            <div className="mt-5">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Verified field evidence
              </h3>
              <ul className="mt-2 space-y-2 text-xs">
                {opp.evidences.map((ev, idx) => (
                  <li key={`${ev.field_name}-${idx}`} className="rounded-lg bg-slate-50 p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-slate-800">{ev.field_name}</span>
                      <span className="text-slate-400">·</span>
                      <span className="text-slate-500">{ev.extraction_method}</span>
                      {ev.verified_by_human ? (
                        <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700">
                          Human verified
                        </span>
                      ) : null}
                    </div>
                    <blockquote className="mt-1.5 border-l-2 border-slate-300 pl-2 italic text-slate-600">
                      {ev.evidence_snippet}
                    </blockquote>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </SectionCard>

        {/* 12. Last updated / checked */}
        <SectionCard id="freshness" number="12" title="Last updated & checked" icon={Clock}>
          <dl className="grid gap-4 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Last verified</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {formatNullableDateTime(opp.last_verified_at)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Published on platform</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {formatNullableDateTime(opp.published_at)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase text-slate-500">Latest source check</dt>
              <dd className="mt-1 font-medium text-slate-900">
                {formatNullableDateTime(opp.updated_at ?? latestSourceSeen)}
              </dd>
            </div>
          </dl>
        </SectionCard>
      </div>
    </div>
  );
}

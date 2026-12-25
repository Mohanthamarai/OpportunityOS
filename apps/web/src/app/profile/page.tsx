"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Lock, Save, User } from "lucide-react";

import { AuthBanner, SessionTokenIndicator } from "@/components/AuthBanner";
import { fetchCategories, fetchMyProfile, updateMyProfile } from "@/lib/api";
import type { Category, OpportunityFormat, UserPersona } from "@/lib/types";

const PERSONAS: Array<{ value: UserPersona; label: string }> = [
  { value: "student", label: "Student" },
  { value: "graduate", label: "Graduate" },
  { value: "researcher", label: "Researcher" },
  { value: "professional", label: "Professional" },
  { value: "founder", label: "Founder" },
  { value: "developer", label: "Developer" },
  { value: "other", label: "Other" },
];

const FORMATS: Array<{ value: OpportunityFormat; label: string }> = [
  { value: "online", label: "Online" },
  { value: "in_person", label: "In person" },
  { value: "hybrid", label: "Hybrid" },
];

function parseList(value: string): string[] {
  return value
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

export default function ProfilePage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);

  const [displayName, setDisplayName] = useState("");
  const [persona, setPersona] = useState<UserPersona>("student");
  const [countryCode, setCountryCode] = useState("");
  const [educationLevel, setEducationLevel] = useState("");
  const [fieldOfStudy, setFieldOfStudy] = useState("");
  const [experienceLevel, setExperienceLevel] = useState("");
  const [timezone, setTimezone] = useState("UTC");
  const [preferredRegions, setPreferredRegions] = useState("");
  const [skills, setSkills] = useState("");
  const [interests, setInterests] = useState("");
  const [preferredLanguages, setPreferredLanguages] = useState("");
  const [preferredCategories, setPreferredCategories] = useState<string[]>([]);
  const [preferredFormats, setPreferredFormats] = useState<OpportunityFormat[]>([]);

  const [isAnonymous, setIsAnonymous] = useState(false);
  const [convertEmail, setConvertEmail] = useState("");
  const [convertPassword, setConvertPassword] = useState("");
  const [converting, setConverting] = useState(false);
  const [convertMsg, setConvertMsg] = useState<string | null>(null);
  const [convertError, setConvertError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAuthRequired(false);

    const [profileRes, catRes, sessRes] = await Promise.all([
      fetchMyProfile(),
      fetchCategories(),
      fetch("/api/auth/session", { cache: "no-store", credentials: "same-origin" }).catch(
        () => null,
      ),
    ]);
    if (sessRes && sessRes.ok) {
      const sess = (await sessRes.json().catch(() => ({}))) as { is_anonymous?: boolean };
      setIsAnonymous(sess.is_anonymous === true);
    }
    if (catRes.ok) {
      setCategories(Array.isArray(catRes.data) ? catRes.data : []);
    }

    if (!profileRes.ok) {
      if (profileRes.status === 401) {
        setAuthRequired(true);
      } else {
        setError(profileRes.error);
      }
      setLoading(false);
      return;
    }

    const p = profileRes.data;
    setDisplayName(p.display_name ?? "");
    setPersona(p.persona ?? "student");
    setCountryCode(p.country_code ?? "");
    setEducationLevel(p.education_level ?? "");
    setFieldOfStudy(p.field_of_study ?? "");
    setExperienceLevel(p.experience_level ?? "");
    setTimezone(p.timezone || "UTC");
    setPreferredRegions((p.preferred_regions ?? []).join(", "));
    setSkills((p.skills ?? []).join(", "));
    setInterests((p.interests ?? []).join(", "));
    setPreferredLanguages((p.preferred_languages ?? []).join(", "));
    setPreferredCategories(p.preferred_categories ?? []);
    setPreferredFormats(p.preferred_formats ?? []);
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const toggleCategory = (slug: string) => {
    setPreferredCategories((prev) =>
      prev.includes(slug) ? prev.filter((c) => c !== slug) : [...prev, slug],
    );
  };

  const toggleFormat = (fmt: OpportunityFormat) => {
    setPreferredFormats((prev) =>
      prev.includes(fmt) ? prev.filter((f) => f !== fmt) : [...prev, fmt],
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setFeedback(null);

    const res = await updateMyProfile({
      display_name: displayName.trim() || null,
      persona,
      country_code: countryCode.trim() ? countryCode.trim().toUpperCase().slice(0, 2) : null,
      education_level: educationLevel.trim() || null,
      field_of_study: fieldOfStudy.trim() || null,
      experience_level: experienceLevel.trim() || null,
      timezone: timezone.trim() || "UTC",
      preferred_regions: parseList(preferredRegions),
      skills: parseList(skills),
      interests: parseList(interests),
      preferred_languages: parseList(preferredLanguages),
      preferred_categories: preferredCategories,
      preferred_formats: preferredFormats,
    });

    setSaving(false);
    if (!res.ok) {
      if (res.status === 401) setAuthRequired(true);
      else setError(res.error);
      return;
    }
    setFeedback("Profile preferences saved.");
  };

  if (loading) {
    return (
      <div className="space-y-4" role="status" aria-live="polite">
        <div className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-80 animate-pulse rounded-2xl border border-slate-200 bg-white" />
      </div>
    );
  }

  if (authRequired) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Profile & Preferences</h1>
        <AuthBanner
          title="Sign in to edit your profile"
          message="Your persona and preferences are private, never publicly visible, and used strictly to improve opportunity relevance."
          onTokenChange={() => void loadData()}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900">
            <User className="h-6 w-6 text-brand-600" aria-hidden="true" />
            Profile & Preferences
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Incomplete profiles are supported. Update only the fields you want to personalize.
          </p>
        </div>
        <SessionTokenIndicator onCleared={() => void loadData()} />
      </header>

      <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600">
        <Lock className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
        <span>Profiles are strictly private and are never exposed on public endpoints.</span>
      </div>

      {isAnonymous ? (
        <section
          aria-live="polite"
          className="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-5 text-xs text-amber-950"
        >
          <div>
            <h2 className="text-sm font-semibold text-amber-900">
              You are using a temporary guest account
            </h2>
            <p className="mt-1 text-amber-800">
              Link an email and password to keep your saved opportunities and collections across
              devices. Signing out or clearing cookies without linking will lose access to guest
              data. Your email must be confirmed before submitting organizer opportunities.
            </p>
          </div>
          {convertError ? (
            <p role="alert" className="font-medium text-rose-700">
              {convertError}
            </p>
          ) : null}
          {convertMsg ? (
            <p role="status" className="font-medium text-emerald-800">
              {convertMsg}
            </p>
          ) : null}
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setConverting(true);
              setConvertError(null);
              setConvertMsg(null);
              try {
                const res = await fetch("/api/auth/convert", {
                  method: "POST",
                  credentials: "same-origin",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ email: convertEmail, password: convertPassword }),
                });
                const body = (await res.json().catch(() => ({}))) as {
                  detail?: string;
                  email_confirmation_required?: boolean;
                };
                if (!res.ok) {
                  setConvertError(body.detail ?? "Unable to link account.");
                  return;
                }
                setConvertPassword("");
                setConvertMsg(
                  body.email_confirmation_required
                    ? "Check your email to confirm your address and complete account upgrade."
                    : "Your account is now permanent.",
                );
                if (!body.email_confirmation_required) {
                  setIsAnonymous(false);
                }
              } catch {
                setConvertError("Unable to reach the authentication service.");
              } finally {
                setConverting(false);
              }
            }}
            className="grid gap-2 sm:grid-cols-3"
          >
            <input
              type="email"
              required
              value={convertEmail}
              onChange={(e) => setConvertEmail(e.target.value)}
              placeholder="you@example.org"
              aria-label="Email address to link"
              className="rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-brand-600"
            />
            <input
              type="password"
              required
              minLength={8}
              value={convertPassword}
              onChange={(e) => setConvertPassword(e.target.value)}
              placeholder="New password (min 8 chars)"
              aria-label="New password"
              className="rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-brand-600"
            />
            <button
              type="submit"
              disabled={converting}
              className="rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
            >
              {converting ? "Linking..." : "Make account permanent"}
            </button>
          </form>
        </section>
      ) : null}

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

      <form
        onSubmit={handleSubmit}
        className="space-y-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label htmlFor="display-name" className="mb-1 block text-xs font-medium text-slate-700">
              Display name
            </label>
            <input
              id="display-name"
              type="text"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Your name"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="persona" className="mb-1 block text-xs font-medium text-slate-700">
              Persona
            </label>
            <select
              id="persona"
              value={persona}
              onChange={(e) => setPersona(e.target.value as UserPersona)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand-600"
            >
              {PERSONAS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="country-code" className="mb-1 block text-xs font-medium text-slate-700">
              Country code (ISO-2)
            </label>
            <input
              id="country-code"
              type="text"
              maxLength={2}
              value={countryCode}
              onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
              placeholder="e.g. IN, US, DE"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="education" className="mb-1 block text-xs font-medium text-slate-700">
              Education level
            </label>
            <input
              id="education"
              type="text"
              value={educationLevel}
              onChange={(e) => setEducationLevel(e.target.value)}
              placeholder="e.g. Undergraduate, Masters, PhD"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="field-study" className="mb-1 block text-xs font-medium text-slate-700">
              Field of study / domain
            </label>
            <input
              id="field-study"
              type="text"
              value={fieldOfStudy}
              onChange={(e) => setFieldOfStudy(e.target.value)}
              placeholder="e.g. Computer Science, Climate Policy"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="timezone" className="mb-1 block text-xs font-medium text-slate-700">
              Timezone
            </label>
            <input
              id="timezone"
              type="text"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              placeholder="UTC"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="experience" className="mb-1 block text-xs font-medium text-slate-700">
              Experience level
            </label>
            <input
              id="experience"
              type="text"
              value={experienceLevel}
              onChange={(e) => setExperienceLevel(e.target.value)}
              placeholder="e.g. Beginner, Intermediate, Senior"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="languages" className="mb-1 block text-xs font-medium text-slate-700">
              Preferred languages (comma-separated)
            </label>
            <input
              id="languages"
              type="text"
              value={preferredLanguages}
              onChange={(e) => setPreferredLanguages(e.target.value)}
              placeholder="en, fr, es"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="regions" className="mb-1 block text-xs font-medium text-slate-700">
              Preferred regions (comma-separated)
            </label>
            <input
              id="regions"
              type="text"
              value={preferredRegions}
              onChange={(e) => setPreferredRegions(e.target.value)}
              placeholder="Global, Europe, North America"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>

          <div>
            <label htmlFor="skills" className="mb-1 block text-xs font-medium text-slate-700">
              Skills (comma-separated)
            </label>
            <input
              id="skills"
              type="text"
              value={skills}
              onChange={(e) => setSkills(e.target.value)}
              placeholder="Python, Machine Learning, Design"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>
        </div>

        <div>
          <label htmlFor="interests" className="mb-1 block text-xs font-medium text-slate-700">
            Interests (comma-separated)
          </label>
          <input
            id="interests"
            type="text"
            value={interests}
            onChange={(e) => setInterests(e.target.value)}
            placeholder="AI safety, open source, public policy, biotech"
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
          />
        </div>

        <div>
          <span className="mb-2 block text-xs font-medium text-slate-700">Preferred formats</span>
          <div className="flex flex-wrap gap-2">
            {FORMATS.map((fmt) => {
              const selected = preferredFormats.includes(fmt.value);
              return (
                <button
                  key={fmt.value}
                  type="button"
                  onClick={() => toggleFormat(fmt.value)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                    selected
                      ? "border-brand-600 bg-brand-600 text-white"
                      : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  {fmt.label}
                </button>
              );
            })}
          </div>
        </div>

        {categories.length > 0 ? (
          <div>
            <span className="mb-2 block text-xs font-medium text-slate-700">
              Preferred categories (15 canonical tracks)
            </span>
            <div className="flex flex-wrap gap-2">
              {categories.map((cat) => {
                const selected = preferredCategories.includes(cat.slug);
                return (
                  <button
                    key={cat.slug}
                    type="button"
                    onClick={() => toggleCategory(cat.slug)}
                    className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                      selected
                        ? "border-brand-600 bg-brand-600 text-white"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    {cat.name_en}
                  </button>
                );
              })}
            </div>
          </div>
        ) : null}

        <div className="flex justify-end border-t border-slate-100 pt-4">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <Save className="h-4 w-4" aria-hidden="true" />
            {saving ? "Saving..." : "Save profile"}
          </button>
        </div>
      </form>
    </div>
  );
}

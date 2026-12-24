"""Deterministic, explainable recommendation scoring for verified published opportunities."""

import re
from dataclasses import dataclass
from typing import Literal

from opportunityos.db.models import Opportunity, SavedSearch, UserProfile

EligibilityStatus = Literal["compatible", "unknown", "conflict"]

_EXCLUDED_LIFECYCLES = frozenset({"closed", "completed", "cancelled", "withdrawn", "archived"})

_HIGH_SCHOOL_ONLY_RE = re.compile(r"\bhigh\s+school(?:\s+students?)?\s+only\b", re.IGNORECASE)
_UNDERGRAD_ONLY_RE = re.compile(
    r"\b(?:undergraduate|undergrad)(?:\s+students?)?\s+only\b", re.IGNORECASE
)
_PHD_ONLY_RE = re.compile(
    r"\b(?:ph\.?d\.?|doctoral|postdoc(?:toral)?)(?:\s+(?:students?|holders?|researchers?))?\s+only\b",
    re.IGNORECASE,
)
_COUNTRY_ONLY_RE = re.compile(
    r"\b(?:only|exclusively)\s+(?:open\s+to\s+|for\s+)?(?:citizens?|residents?|nationals?|students?)\s+(?:of|in|from)\b"
    r"|\b(?:citizens?|residents?|nationals?)\s+(?:of|in)\s+[A-Za-z\s]+\s+only\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RecommendationResult:
    opportunity: Opportunity
    score: float
    eligibility_status: EligibilityStatus
    reasons: list[str]


def _normalize_tokens(values: list[str] | None) -> list[str]:
    if not values:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        token = str(raw).strip().lower()
        if token and token not in seen:
            seen.add(token)
            cleaned.append(token)
    return cleaned


def _opportunity_text(opp: Opportunity) -> str:
    parts = [
        opp.title or "",
        opp.summary or "",
        opp.description or "",
        opp.eligibility_summary or "",
        opp.category.name_en if opp.category else "",
        opp.category.slug if opp.category else "",
    ]
    return " ".join(parts).lower()


def evaluate_eligibility(
    opp: Opportunity,
    profile: UserProfile | None,
) -> tuple[EligibilityStatus, list[str]]:
    """Classify opportunity applicant eligibility relative to a user profile.

    Structured country eligibility semantics (``opportunity_eligibility_countries``):
    - ``is_global = TRUE``: globally eligible unless user's country is explicitly excluded.
    - Non-global with ``included`` rules: included -> compatible; outside list -> conflict.
    - Excluded country: always ``conflict``.
    - Non-global with ``excluded``-only rules: excluded -> conflict; other countries -> ``unknown``.
    - No eligibility info: ``unknown``.
    - Host/event location (``opportunities.country_code``) is NEVER used to infer eligibility.
    - Unknown user country is NEVER treated as compatible merely because it is not excluded.
    """
    elig_rows = list(getattr(opp, "eligibility_countries", None) or [])
    included = {r.country_code.upper() for r in elig_rows if r.rule_type == "included"}
    excluded = {r.country_code.upper() for r in elig_rows if r.rule_type == "excluded"}
    eligibility_text = (opp.eligibility_summary or "").strip()

    if profile is None:
        return "unknown", ["Complete your profile to evaluate eligibility compatibility."]

    reasons: list[str] = []
    user_country = (profile.country_code or "").strip().upper() or None
    user_persona = (profile.persona or "").strip().lower() or None
    user_edu = (profile.education_level or "").strip().lower() or None

    # 1. Explicit education / persona restriction conflict checks
    if eligibility_text:
        if _HIGH_SCHOOL_ONLY_RE.search(eligibility_text) and (
            user_edu
            in {
                "undergraduate",
                "bachelor",
                "bachelors",
                "master",
                "masters",
                "graduate",
                "phd",
                "doctoral",
            }
            or user_persona in {"graduate", "researcher", "professional", "founder"}
        ):
            return "conflict", ["Restricted to high school students only."]

        if _UNDERGRAD_ONLY_RE.search(eligibility_text) and (
            user_edu in {"master", "masters", "phd", "doctoral"}
            or user_persona in {"researcher", "professional", "founder"}
        ):
            return "conflict", ["Restricted to undergraduate students only."]

        if _PHD_ONLY_RE.search(eligibility_text) and (
            user_edu in {"high_school", "undergraduate", "bachelor", "bachelors"}
            or (user_persona == "student" and user_edu not in {"phd", "doctoral"})
        ):
            return "conflict", ["Restricted to PhD/doctoral candidates or holders only."]

    # 2. Structured multi-country applicant eligibility matrix
    geo_status: EligibilityStatus = "unknown"
    if opp.is_global:
        if user_country and user_country in excluded:
            return "conflict", [f"Applicants from {user_country} are excluded."]
        if included:
            # Invalid state guard (is_global with included rules): never falsely declare compatible
            return "unknown", [
                "Conflicting global and restricted-country eligibility rules; verify officially."
            ]
        if user_country:
            geo_status = "compatible"
            reasons.append("Open globally to applicants in your country.")
        elif excluded:
            geo_status = "unknown"
            reasons.append(
                "Open globally with country exclusions; add your country to confirm eligibility."
            )
        else:
            geo_status = "compatible"
            reasons.append("Open globally.")
    elif included:
        if not user_country:
            geo_status = "unknown"
            reasons.append("Restricted to specific countries; add your country to confirm.")
        elif user_country in excluded:
            return "conflict", [f"Applicants from {user_country} are excluded."]
        elif user_country in included:
            geo_status = "compatible"
            reasons.append(f"Open to applicants from your country ({user_country}).")
        else:
            return (
                "conflict",
                [f"Eligibility is restricted to {', '.join(sorted(included))}."],
            )
    elif excluded:
        if user_country and user_country in excluded:
            return "conflict", [f"Applicants from {user_country} are excluded."]
        # Exclusion-only on a non-global opportunity MUST NOT imply all other countries are eligible.
        geo_status = "unknown"
        reasons.append(
            "Country exclusions are listed without full eligibility criteria; verify officially."
        )
    else:
        # No structured eligibility rules. Never infer applicant eligibility from host country_code.
        if not eligibility_text:
            return "unknown", ["Eligibility criteria are not specified by the organizer."]
        if _COUNTRY_ONLY_RE.search(eligibility_text):
            return "unknown", ["Eligibility text mentions country restrictions; verify officially."]

    # 3. Textual positive alignment signals (only when no geo conflict)
    if eligibility_text:
        lower_elig = eligibility_text.lower()
        if user_persona and user_persona in lower_elig:
            reasons.append(f"Eligibility mentions {user_persona}s.")
        if user_edu and user_edu.replace("_", " ") in lower_elig:
            reasons.append(f"Eligibility aligns with your education level ({user_edu}).")

    if geo_status == "compatible":
        return "compatible", reasons
    if any(
        r.startswith("Eligibility mentions ") or r.startswith("Eligibility aligns ")
        for r in reasons
    ) and not (excluded and not opp.is_global and not included):
        return "compatible", reasons
    if reasons:
        return "unknown", reasons
    return "unknown", ["Eligibility text present; verify full criteria on the official page."]


def score_recommendations(
    opportunities: list[Opportunity],
    profile: UserProfile | None,
    saved_searches: list[SavedSearch],
    *,
    limit: int = 20,
) -> list[RecommendationResult]:
    """Deterministically score published verified opportunities and drop conflicting ones."""
    pref_categories = set(_normalize_tokens(profile.preferred_categories_json if profile else None))
    pref_formats = set(_normalize_tokens(profile.preferred_formats_json if profile else None))
    pref_regions = {
        r.strip().upper()
        for r in (profile.preferred_regions_json if profile else None) or []
        if str(r).strip()
    }
    user_country = (profile.country_code or "").strip().upper() if profile else ""
    interests = _normalize_tokens(profile.interests_json if profile else None)
    skills = _normalize_tokens(profile.skills_json if profile else None)
    field_of_study = (profile.field_of_study or "").strip().lower() if profile else ""
    pref_languages = set(_normalize_tokens(profile.preferred_languages_json if profile else None))

    results: list[RecommendationResult] = []

    for opp in opportunities:
        if not opp.is_published or opp.verification_status != "verified":
            continue
        if opp.lifecycle_status in _EXCLUDED_LIFECYCLES:
            continue

        eligibility_status, elig_reasons = evaluate_eligibility(opp, profile)
        if eligibility_status == "conflict":
            continue

        score = 0.0
        reasons: list[str] = []
        opp_text = _opportunity_text(opp)

        # Category preference match
        if opp.category and opp.category.slug.lower() in pref_categories:
            score += 30.0
            reasons.append(f"Matches preferred category: {opp.category.name_en}.")

        # Format preference match
        if opp.format and opp.format.lower() in pref_formats:
            score += 15.0
            reasons.append(f"Matches preferred format: {opp.format.replace('_', ' ')}.")

        # Region / country match
        if opp.is_global:
            score += 10.0
            reasons.append("Open to applicants worldwide.")
        elif opp.country_code:
            cc = opp.country_code.upper()
            if user_country and cc == user_country:
                score += 20.0
                reasons.append(f"Located in your country ({cc}).")
            elif cc in pref_regions:
                score += 15.0
                reasons.append(f"Matches your preferred region ({cc}).")

        # Language match
        if pref_languages and opp.language_code.lower() in pref_languages:
            score += 5.0
            reasons.append(f"Available in your preferred language ({opp.language_code}).")

        # Field of study match
        if field_of_study and field_of_study in opp_text:
            score += 15.0
            reasons.append(f"Relevant to your field of study ({field_of_study}).")

        # Interests match
        matched_interests = [item for item in interests if item in opp_text]
        if matched_interests:
            score += min(25.0, 10.0 * len(matched_interests))
            reasons.append(f"Matches your interests: {', '.join(matched_interests[:3])}.")

        # Skills match
        matched_skills = [item for item in skills if item in opp_text]
        if matched_skills:
            score += min(20.0, 8.0 * len(matched_skills))
            reasons.append(f"Matches your skills: {', '.join(matched_skills[:3])}.")

        # Saved search alignment
        for saved_search in saved_searches:
            fq = saved_search.filter_query or {}
            ss_matched = False
            ss_category = str(fq.get("category") or "").strip().lower()
            ss_format = str(fq.get("format") or "").strip().lower()
            ss_q = str(fq.get("q") or "").strip().lower()
            ss_country = str(fq.get("country") or "").strip().upper()
            if ss_category and opp.category and opp.category.slug.lower() == ss_category:
                ss_matched = True
            if ss_format and opp.format and opp.format.lower() == ss_format:
                ss_matched = True
            if ss_country and opp.country_code and opp.country_code.upper() == ss_country:
                ss_matched = True
            if ss_q and ss_q in opp_text:
                ss_matched = True
            if ss_matched:
                score += 12.0
                reasons.append(f"Matches saved search '{saved_search.name}'.")

        # Lifecycle readiness bonus (small deterministic tie-breaker)
        if opp.lifecycle_status in {"open", "closing_soon"}:
            score += 5.0
            reasons.append(f"Currently {opp.lifecycle_status.replace('_', ' ')}.")

        # Ensure eligibility note is included without duplicating identical strings
        for note in elig_reasons:
            if note not in reasons:
                reasons.append(note)

        if not reasons:
            reasons.append("Published and verified opportunity.")

        results.append(
            RecommendationResult(
                opportunity=opp,
                score=round(score, 2),
                eligibility_status=eligibility_status,
                reasons=reasons,
            )
        )

    results.sort(
        key=lambda r: (
            -r.score,
            r.opportunity.deadline_at is None,
            r.opportunity.deadline_at.isoformat() if r.opportunity.deadline_at else "",
            r.opportunity.title.lower(),
        )
    )
    return results[:limit]

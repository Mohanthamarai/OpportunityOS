from dataclasses import dataclass

from opportunityos.db.seed_categories import CANONICAL_CATEGORIES
from opportunityos.modules.intelligence.schemas import ClassificationSuggestion

CANONICAL_CATEGORY_SLUGS: frozenset[str] = frozenset(c["slug"] for c in CANONICAL_CATEGORIES)


@dataclass(frozen=True)
class ValidatedClassification:
    primary_category_slug: str | None
    valid_category_slugs: list[str]
    rejected_invalid_slugs: list[str]
    subcategory_suggestions: list[str]
    confidence: float | None
    explanation: str | None
    status: str  # 'pending_review' | 'uncertain' | 'rejected'


def validate_classification(suggestion: ClassificationSuggestion) -> ValidatedClassification:
    """Deterministically validate AI category suggestions against the 15 canonical slugs."""
    valid: list[str] = []
    rejected: list[str] = []

    raw_slugs = list(suggestion.category_slugs)
    if suggestion.primary_category_slug:
        raw_slugs = [suggestion.primary_category_slug] + raw_slugs

    for slug in raw_slugs:
        norm = str(slug).strip().lower()
        if not norm:
            continue
        if norm in CANONICAL_CATEGORY_SLUGS:
            if norm not in valid:
                valid.append(norm)
        elif norm not in rejected:
            rejected.append(norm)

    primary = (
        suggestion.primary_category_slug.strip().lower()
        if suggestion.primary_category_slug
        and suggestion.primary_category_slug.strip().lower() in CANONICAL_CATEGORY_SLUGS
        else (valid[0] if valid else None)
    )

    if not valid:
        status = "rejected" if rejected else "uncertain"
    elif primary is None or (suggestion.confidence is not None and suggestion.confidence < 0.6):
        status = "uncertain"
    else:
        status = "pending_review"

    return ValidatedClassification(
        primary_category_slug=primary,
        valid_category_slugs=valid,
        rejected_invalid_slugs=rejected,
        subcategory_suggestions=[
            s.strip() for s in suggestion.subcategory_suggestions if s.strip()
        ],
        confidence=suggestion.confidence,
        explanation=suggestion.explanation,
        status=status,
    )

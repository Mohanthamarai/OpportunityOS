from dataclasses import dataclass

# Source authority precedence (higher integer = more authoritative).
# Policy rule: secondary_aggregator / community_submitted MUST NEVER override official_*.
AUTHORITY_PRECEDENCE: dict[str, int] = {
    "official_organizer": 100,
    "official_government": 95,
    "official_institution": 90,
    "official_funder": 90,
    "secondary_aggregator": 40,
    "community_submitted": 20,
    "unknown": 0,
}

OFFICIAL_AUTHORITIES = frozenset(
    {
        "official_organizer",
        "official_government",
        "official_institution",
        "official_funder",
    }
)


@dataclass(frozen=True)
class SourceConflictDecision:
    has_conflict: bool
    preferred_side: str  # "official" | "human_review"
    reason: str


def evaluate_source_conflict(
    *,
    existing_authority: str,
    incoming_authority: str,
    existing_value: object,
    incoming_value: object,
) -> SourceConflictDecision:
    """Determine conflict handling without ever allowing secondary sources to override official."""
    if existing_value == incoming_value:
        return SourceConflictDecision(
            has_conflict=False, preferred_side="official", reason="values_match"
        )

    existing_rank = AUTHORITY_PRECEDENCE.get(existing_authority, 0)
    incoming_rank = AUTHORITY_PRECEDENCE.get(incoming_authority, 0)

    if (
        existing_authority in OFFICIAL_AUTHORITIES
        and incoming_authority not in OFFICIAL_AUTHORITIES
    ):
        return SourceConflictDecision(
            has_conflict=True,
            preferred_side="official",
            reason="secondary_source_cannot_override_official_source",
        )

    if incoming_rank > existing_rank:
        return SourceConflictDecision(
            has_conflict=True,
            preferred_side="human_review",
            reason="higher_authority_source_differs_requires_review",
        )

    return SourceConflictDecision(
        has_conflict=True,
        preferred_side="human_review",
        reason="conflicting_values_require_reviewer_decision",
    )

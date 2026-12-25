from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    slug: str
    name_en: str
    description_en: str | None = None
    labels_i18n: dict = Field(default_factory=dict)
    is_active: bool
    sort_order: int
    published_count: int = 0


class OpportunitySourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    original_url: str
    canonical_url: str
    is_primary: bool
    first_seen_at: datetime
    last_seen_at: datetime


class FieldEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field_name: str
    extracted_value_json: str
    evidence_snippet: str
    extraction_method: str
    confidence: Decimal | None = None
    verified_by_human: bool


class OrganizationSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    website_url: str | None = None
    country_code: str | None = None
    trust_tier: str


class OpportunitySummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    canonical_slug: str
    title: str
    summary: str | None = None
    category_slug: str
    category_name: str
    organization_name: str | None = None
    language_code: str
    format: str | None = None
    country_code: str | None = None
    is_global: bool
    eligible_countries_included: list[str] = Field(default_factory=list)
    eligible_countries_excluded: list[str] = Field(default_factory=list)
    deadline_at: datetime | None = None
    original_deadline_text: str | None = None
    fee_amount: Decimal | None = None
    fee_currency: str | None = None
    reward_amount: Decimal | None = None
    reward_currency: str | None = None
    reward_summary: str | None = None
    verification_status: str
    lifecycle_status: str
    official_url: str | None = None
    application_url: str | None = None
    last_verified_at: datetime | None = None
    # Populated ONLY when a public search matches via a reviewed, non-stale translation.
    # Canonical `title` and `summary` above are always preserved unchanged.
    matched_translation_language: str | None = None
    matched_translation_title: str | None = None
    matched_translation_summary: str | None = None
    matched_translation_source: str | None = None


class OpportunityDetailOut(OpportunitySummaryOut):
    description: str | None = None
    region: str | None = None
    city: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    timezone_hint: str | None = None
    eligibility_summary: str | None = None
    confidence_score: Decimal | None = None
    published_at: datetime | None = None
    organization: OrganizationSummaryOut | None = None
    sources: list[OpportunitySourceOut] = Field(default_factory=list)
    evidences: list[FieldEvidenceOut] = Field(default_factory=list)


class PaginatedOpportunitiesOut(BaseModel):
    items: list[OpportunitySummaryOut]
    total: int
    limit: int
    offset: int


class UserProfileOut(BaseModel):
    user_id: str
    email: str | None = None
    role: str

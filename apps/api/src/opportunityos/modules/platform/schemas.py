from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from opportunityos.modules.opportunities.schemas import OpportunitySummaryOut

PersonaType = Literal[
    "student",
    "graduate",
    "researcher",
    "professional",
    "founder",
    "developer",
    "other",
]
TrackStatusType = Literal[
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
]
NotifyFrequencyType = Literal["off", "daily", "weekly"]
EligibilityStatusType = Literal["compatible", "unknown", "conflict"]
CalendarEventSourceType = Literal["organizer", "personal"]
CalendarEventType = Literal["deadline", "starts_at", "ends_at", "personal_deadline", "reminder"]


# --- Profile ---


class UserProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    persona: PersonaType | None = None
    country_code: str | None = Field(
        default=None, min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$"
    )
    preferred_regions: list[str] = Field(default_factory=list, max_length=30)
    education_level: str | None = Field(default=None, max_length=64)
    field_of_study: str | None = Field(default=None, max_length=120)
    skills: list[str] = Field(default_factory=list, max_length=50)
    interests: list[str] = Field(default_factory=list, max_length=50)
    preferred_categories: list[str] = Field(default_factory=list, max_length=20)
    preferred_formats: list[Literal["online", "in_person", "hybrid"]] = Field(
        default_factory=list, max_length=3
    )
    experience_level: str | None = Field(default=None, max_length=32)
    preferred_languages: list[str] = Field(default_factory=list, max_length=15)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)


class UserProfileDetailOut(BaseModel):
    user_id: str
    display_name: str | None = None
    persona: str | None = None
    country_code: str | None = None
    preferred_regions: list[str] = Field(default_factory=list)
    education_level: str | None = None
    field_of_study: str | None = None
    skills: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    preferred_categories: list[str] = Field(default_factory=list)
    preferred_formats: list[str] = Field(default_factory=list)
    experience_level: str | None = None
    preferred_languages: list[str] = Field(default_factory=list)
    timezone: str = "UTC"
    is_complete: bool = False
    updated_at: datetime | None = None


# --- Saved / Bookmarks ---


class SavedOpportunityIn(BaseModel):
    opportunity_id: str = Field(min_length=1, max_length=64)
    personal_note: str | None = Field(default=None, max_length=2000)


class SavedOpportunityOut(BaseModel):
    id: str
    opportunity_id: str
    track_status: str
    personal_note: str | None = None
    is_active: bool
    is_available: bool = True
    updated_at: datetime
    opportunity: OpportunitySummaryOut


class DeleteStatusOut(BaseModel):
    removed: bool
    id: str


# --- Collections ---


class CollectionCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)


class CollectionItemIn(BaseModel):
    opportunity_id: str = Field(min_length=1, max_length=64)


class CollectionItemOut(BaseModel):
    id: str
    collection_id: str
    opportunity_id: str
    is_available: bool = True
    created_at: datetime
    opportunity: OpportunitySummaryOut


class CollectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None = None
    item_count: int = 0
    created_at: datetime
    updated_at: datetime
    items: list[CollectionItemOut] = Field(default_factory=list)


# --- Saved Searches ---


class SavedSearchCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    filter_query: dict = Field(default_factory=dict)
    notify_frequency: NotifyFrequencyType = "off"


class SavedSearchPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    filter_query: dict | None = None
    notify_frequency: NotifyFrequencyType | None = None


class SavedSearchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    filter_query: dict
    notify_frequency: str
    created_at: datetime


# --- Recommendations ---


class RecommendationItemOut(BaseModel):
    opportunity: OpportunitySummaryOut
    score: float
    eligibility_status: EligibilityStatusType
    reasons: list[str] = Field(default_factory=list)


class RecommendationsOut(BaseModel):
    items: list[RecommendationItemOut]
    total: int
    profile_complete: bool


# --- Application Tracker ---


class ApplicationCreateIn(BaseModel):
    opportunity_id: str = Field(min_length=1, max_length=64)
    track_status: TrackStatusType = "interested"
    personal_note: str | None = Field(default=None, max_length=4000)
    applied_at: datetime | None = None
    personal_deadline_at: datetime | None = None
    application_url: str | None = Field(default=None, max_length=2000)


class ApplicationPatchIn(BaseModel):
    track_status: TrackStatusType | None = None
    personal_note: str | None = Field(default=None, max_length=4000)
    applied_at: datetime | None = None
    personal_deadline_at: datetime | None = None
    application_url: str | None = Field(default=None, max_length=2000)
    status_note: str | None = Field(default=None, max_length=1000)


class ApplicationOut(BaseModel):
    id: str
    opportunity_id: str
    track_status: str
    personal_note: str | None = None
    applied_at: datetime | None = None
    personal_deadline_at: datetime | None = None
    application_url: str | None = None
    is_active: bool
    is_available: bool = True
    updated_at: datetime
    external_confirmation: Literal[False] = False
    opportunity: OpportunitySummaryOut


class ApplicationStatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tracked_id: str
    from_status: str | None = None
    to_status: str
    note: str | None = None
    created_at: datetime


# --- Notifications & Preferences ---


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    opportunity_id: str | None = None
    notification_type: str
    title: str
    body: str
    dedup_key: str
    delivery_status: str
    is_read: bool
    scheduled_for: datetime | None = None
    created_at: datetime


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    total: int
    unread_count: int


class NotificationPreferenceIn(BaseModel):
    in_app_enabled: bool = True
    saved_search_alerts: bool = True
    deadline_reminders: bool = True
    reminder_days_before: int = Field(default=3, ge=0, le=90)


class NotificationPreferenceOut(BaseModel):
    user_id: str
    in_app_enabled: bool = True
    saved_search_alerts: bool = True
    deadline_reminders: bool = True
    reminder_days_before: int = 3
    updated_at: datetime | None = None


# --- Calendar ---


class ReminderCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    remind_at: datetime
    timezone_hint: str = Field(default="UTC", max_length=64)
    opportunity_id: str | None = None


class ReminderPatchIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    remind_at: datetime | None = None
    timezone_hint: str | None = Field(default=None, max_length=64)
    status: Literal["scheduled", "cancelled"] | None = None


class ReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    opportunity_id: str | None = None
    title: str
    remind_at: datetime
    timezone_hint: str | None = None
    status: str
    created_at: datetime


class CalendarEventOut(BaseModel):
    id: str
    title: str
    event_at: datetime
    event_type: CalendarEventType
    event_source: CalendarEventSourceType
    timezone_hint: str | None = None
    opportunity_id: str | None = None
    opportunity_slug: str | None = None
    category_slug: str | None = None
    lifecycle_status: str | None = None


class CalendarOut(BaseModel):
    items: list[CalendarEventOut]
    total: int

export interface Category {
  id: string;
  slug: string;
  name_en: string;
  description_en: string | null;
  labels_i18n: Record<string, string>;
  is_active: boolean;
  sort_order: number;
  published_count: number;
}

export type OpportunityFormat = "online" | "in_person" | "hybrid";

export type OpportunitySort = "relevance" | "deadline" | "recent";

export interface OrganizationSummary {
  id: string;
  name: string;
  website_url: string | null;
  country_code: string | null;
  trust_tier: string;
}

export interface OpportunitySummary {
  id: string;
  canonical_slug: string;
  title: string;
  summary: string | null;
  category_slug: string;
  category_name: string;
  organization_name: string | null;
  language_code: string;
  format: OpportunityFormat | null;
  country_code: string | null;
  is_global: boolean;
  eligible_countries_included?: string[];
  eligible_countries_excluded?: string[];
  deadline_at: string | null;
  original_deadline_text?: string | null;
  fee_amount?: string | null;
  fee_currency?: string | null;
  reward_amount: string | null;
  reward_currency: string | null;
  reward_summary: string | null;
  verification_status: string;
  lifecycle_status: string;
  official_url: string | null;
  application_url: string | null;
  last_verified_at: string | null;
  matched_translation_language?: string | null;
  matched_translation_title?: string | null;
  matched_translation_summary?: string | null;
  matched_translation_source?: string | null;
}

export interface OpportunitySource {
  original_url: string;
  canonical_url: string;
  is_primary: boolean;
  first_seen_at: string;
  last_seen_at: string;
}

export interface FieldEvidence {
  field_name: string;
  extracted_value_json: string;
  evidence_snippet: string;
  extraction_method: string;
  confidence: string | null;
  verified_by_human: boolean;
}

export interface OpportunityDetail extends OpportunitySummary {
  description: string | null;
  region: string | null;
  city: string | null;
  starts_at: string | null;
  ends_at: string | null;
  timezone_hint: string | null;
  eligibility_summary: string | null;
  confidence_score: string | null;
  published_at: string | null;
  organization: OrganizationSummary | null;
  sources: OpportunitySource[];
  evidences: FieldEvidence[];
  // Optional extended fields if provided by future API revisions
  fee_summary?: string | null;
  is_free?: boolean | null;
  application_process?: string | null;
  required_documents?: string[] | string | null;
  updated_at?: string | null;
}

export interface PaginatedOpportunities {
  items: OpportunitySummary[];
  total: number;
  limit: number;
  offset: number;
}

// Phase 5 Personal Platform Types

export type UserPersona =
  | "student"
  | "graduate"
  | "researcher"
  | "professional"
  | "founder"
  | "developer"
  | "other";

export interface UserProfile {
  user_id?: string;
  display_name: string | null;
  persona: UserPersona | null;
  country_code: string | null;
  preferred_regions: string[];
  education_level: string | null;
  field_of_study: string | null;
  skills: string[];
  interests: string[];
  preferred_categories: string[];
  preferred_formats: OpportunityFormat[];
  experience_level: string | null;
  preferred_languages: string[];
  timezone: string;
  updated_at?: string | null;
}

export interface UserProfilePayload {
  display_name?: string | null;
  persona?: UserPersona | null;
  country_code?: string | null;
  preferred_regions?: string[];
  education_level?: string | null;
  field_of_study?: string | null;
  skills?: string[];
  interests?: string[];
  preferred_categories?: string[];
  preferred_formats?: OpportunityFormat[];
  experience_level?: string | null;
  preferred_languages?: string[];
  timezone?: string;
}

export interface SavedOpportunityItem {
  id: string;
  opportunity_id: string;
  opportunity?: OpportunitySummary | null;
  title?: string | null;
  canonical_slug?: string | null;
  category_name?: string | null;
  deadline_at?: string | null;
  format?: OpportunityFormat | null;
  verification_status?: string | null;
  lifecycle_status?: string | null;
  organization_name?: string | null;
  created_at?: string | null;
  notes?: string | null;
}

export interface CollectionItem {
  id: string;
  collection_id: string;
  opportunity_id: string;
  opportunity?: OpportunitySummary | null;
  created_at?: string | null;
}

export interface OpportunityCollection {
  id: string;
  name: string;
  description: string | null;
  items?: CollectionItem[];
  item_count?: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SavedSearch {
  id: string;
  name: string;
  query_text: string | null;
  filters_json: Record<string, unknown>;
  alerts_enabled?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export type ApplicationStatus =
  | "interested"
  | "saved"
  | "preparing"
  | "applying"
  | "submitted"
  | "applied"
  | "shortlisted"
  | "interview"
  | "selected"
  | "won"
  | "rejected"
  | "withdrawn"
  | "archived";

export interface TrackedApplication {
  id: string;
  opportunity_id: string;
  track_status: ApplicationStatus;
  personal_note: string | null;
  applied_at: string | null;
  personal_deadline_at: string | null;
  application_url: string | null;
  is_active: boolean;
  external_confirmation?: false;
  opportunity?: OpportunitySummary | null;
  title?: string | null;
  canonical_slug?: string | null;
  deadline_at?: string | null;
  organization_name?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ApplicationStatusHistoryItem {
  id: string;
  tracked_id: string;
  from_status: string | null;
  to_status: string;
  note: string | null;
  created_at: string;
}

export interface NotificationItem {
  id: string;
  opportunity_id: string | null;
  notification_type: string;
  title: string;
  body: string;
  delivery_status: string;
  is_read: boolean;
  scheduled_for: string | null;
  created_at: string;
}

export interface NotificationPreference {
  in_app_enabled: boolean;
  saved_search_alerts: boolean;
  deadline_reminders: boolean;
  reminder_days_before: number;
  updated_at?: string | null;
}

export interface NotificationListResponse {
  items: NotificationItem[];
  total: number;
  unread_count: number;
}

export interface CalendarEvent {
  id: string;
  title: string;
  event_at: string;
  event_type: string;
  event_source: "organizer" | "personal";
  opportunity_id?: string | null;
  opportunity_slug?: string | null;
  category_slug?: string | null;
  lifecycle_status?: string | null;
  timezone_hint?: string | null;
}

export interface CalendarResponse {
  items: CalendarEvent[];
  total: number;
}

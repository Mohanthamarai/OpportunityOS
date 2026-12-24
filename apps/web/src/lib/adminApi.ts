import { getStoredAccessToken } from "./api";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000"
).replace(/\/$/, "");

export type AdminResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number | null; error: string };

export async function adminFetch<T>(
  path: string,
  init?: RequestInit,
): Promise<AdminResult<T>> {
  const token = getStoredAccessToken();
  const authHeader: Record<string, string> = token
    ? { Authorization: `Bearer ${token}` }
    : {};
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...authHeader,
        ...(init?.headers ?? {}),
      },
    });
    if (!res.ok) {
      let detail = `Request failed (${res.status}).`;
      try {
        const body = (await res.json()) as { detail?: string };
        if (typeof body.detail === "string") detail = body.detail;
      } catch {
        // ignore JSON error
      }
      return { ok: false, status: res.status, error: detail };
    }
    return { ok: true, data: (await res.json()) as T };
  } catch {
    return {
      ok: false,
      status: null,
      error: "Unable to reach the OpportunityOS API.",
    };
  }
}

export interface AdminOverview {
  generated_at: string;
  published_opportunities: number;
  unpublished_opportunities: number;
  candidates_pending_review: number;
  candidates_duplicate_suspect: number;
  total_sources: number;
  enabled_sources: number;
  healthy_sources: number;
  degraded_sources: number;
  unhealthy_sources: number;
  open_circuits: number;
  recent_runs_succeeded: number;
  recent_runs_failed: number;
  fields_pending: number;
  fields_evidence_supported: number;
  fields_verified: number;
  fields_conflicting: number;
  unresolved_source_conflicts: number;
  ai_runs_total: number;
  ai_runs_succeeded: number;
  ai_runs_failed: number;
  ai_total_input_tokens: number | null;
  ai_total_output_tokens: number | null;
  ai_estimated_cost_usd: string | null;
  registered_users: number;
  active_saved_or_tracked: number;
  in_app_notifications_total: number;
  in_app_notifications_unread: number;
}

export interface ComponentHealth {
  component: string;
  status: "healthy" | "degraded" | "unavailable" | "unknown";
  detail: string;
  checked_at: string;
}

export interface SystemHealth {
  overall_status: "healthy" | "degraded" | "unavailable";
  components: ComponentHealth[];
}

export interface AIOverview {
  configured_provider: string;
  configured_model: string | null;
  api_key_configured: boolean;
  pricing_configured: boolean;
  runs_total: number;
  runs_succeeded: number;
  runs_failed: number;
  avg_latency_ms: number | null;
  total_input_tokens: number | null;
  total_output_tokens: number | null;
  estimated_cost_usd: string | null;
  evidence_matched_count: number;
  evidence_fabricated_rejected_count: number;
  evidence_invalid_value_count: number;
  classifications_uncertain_count: number;
  classifications_with_invalid_slugs_count: number;
}

export interface AdminSource {
  id: string;
  name: string;
  connector_type: string;
  connector_key: string;
  permission_status: string;
  access_policy_approved: boolean;
  is_enabled: boolean;
  health_status: string;
  circuit_state: string;
  consecutive_failures: number;
  rate_limit_per_minute: number;
  poll_interval_minutes: number;
  last_success_at: string | null;
  last_error_message: string | null;
}

export interface AdminCandidate {
  id: string;
  source_id: string;
  title: string;
  original_url: string;
  status: string;
  is_published: boolean;
  category_slugs_json: string[];
  created_at: string;
}

export interface AdminRun {
  id: string;
  source_id: string;
  status: string;
  items_fetched: number;
  items_new: number;
  items_updated: number;
  items_unchanged: number;
  items_flagged: number;
  duration_ms: number | null;
  error_code: string | null;
  error_summary: string | null;
  started_at: string;
}

export interface AdminAuditLog {
  id: string;
  actor_user_id: string | null;
  actor_type: string;
  action: string;
  entity_type: string;
  entity_id: string;
  created_at: string;
}

export interface AdminUserRow {
  id: string;
  email: string;
  display_name: string | null;
  role: string;
  preferred_language: string;
  created_at: string;
}

export interface AdminAnalytics {
  generated_at: string;
  by_category: { slug: string; name_en: string; published_count: number }[];
  by_country: { country_code: string; count: number }[];
  by_format: { status: string; count: number }[];
  by_lifecycle: { status: string; count: number }[];
  by_verification: { status: string; count: number }[];
  ai_by_status: { status: string; count: number }[];
  metric_notes: Record<string, string>;
}

export interface AdminOpportunityRow {
  id: string;
  canonical_slug: string;
  title: string;
  verification_status: string;
  lifecycle_status: string;
  is_published: boolean;
  version: number;
  country_code: string | null;
  deadline_at: string | null;
}

import type {
  ApplicationStatus,
  ApplicationStatusHistoryItem,
  CalendarEvent,
  CalendarResponse,
  Category,
  NotificationItem,
  NotificationListResponse,
  NotificationPreference,
  OpportunityCollection,
  OpportunityDetail,
  OpportunitySort,
  PaginatedOpportunities,
  SavedOpportunityItem,
  SavedSearch,
  TrackedApplication,
  UserProfile,
  UserProfilePayload,
} from "./types";

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number | null; error: string };

const LEGACY_TOKEN_STORAGE_KEY = "opportunityos_access_token";

export function getApiBase(): string {
  const isServer = typeof window === "undefined";
  const base = isServer
    ? process.env.NEXT_INTERNAL_API_BASE_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL
    : process.env.NEXT_PUBLIC_API_BASE_URL;
  return (base ?? "http://localhost:8000").replace(/\/$/, "");
}

/** Remove any legacy localStorage JWT left over from pre-SSR builds. */
export function clearLegacyStoredToken(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(LEGACY_TOKEN_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

export async function logoutSession(): Promise<boolean> {
  clearLegacyStoredToken();
  try {
    const res = await fetch("/api/auth/logout", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
    });
    return res.ok;
  } catch {
    return false;
  }
}

async function parseErrorMessage(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return "Invalid request parameter or payload.";
  } catch {
    // ignore JSON parse failure
  }
  return `API request failed with status ${res.status}.`;
}

async function apiRequest<T>(
  path: string,
  options: RequestInit & { requireAuth?: boolean; nextRevalidate?: number } = {},
): Promise<ApiResult<T>> {
  const { requireAuth = false, nextRevalidate, headers: customHeaders, ...rest } = options;
  const headers = new Headers(customHeaders);

  if (rest.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  // Authenticated requests route through the same-origin Next.js BFF (/api/bff/*),
  // which reads the HttpOnly Supabase session cookie server-side and attaches the
  // Bearer token to FastAPI. Zero tokens ever reach browser JS or localStorage.
  const targetUrl =
    requireAuth && path.startsWith("/api/v1/")
      ? `/api/bff/${path.slice("/api/v1/".length)}`
      : `${getApiBase()}${path}`;

  const fetchOpts: RequestInit = {
    ...rest,
    headers,
  };
  if (requireAuth) {
    fetchOpts.credentials = "same-origin";
  }
  if (typeof nextRevalidate === "number") {
    fetchOpts.next = { revalidate: nextRevalidate };
  } else {
    fetchOpts.cache = "no-store";
  }

  try {
    const res = await fetch(targetUrl, fetchOpts);
    if (!res.ok) {
      return { ok: false, status: res.status, error: await parseErrorMessage(res) };
    }
    if (res.status === 204) {
      return { ok: true, data: undefined as T };
    }
    const text = await res.text();
    if (!text) {
      return { ok: true, data: undefined as T };
    }
    return { ok: true, data: JSON.parse(text) as T };
  } catch {
    return {
      ok: false,
      status: null,
      error: "Unable to reach the OpportunityOS API. Verify the backend service is running.",
    };
  }
}

// ---------- Public Discovery Endpoints ----------

export async function fetchCategories(): Promise<ApiResult<Category[]>> {
  return apiRequest<Category[]>("/api/v1/categories", { nextRevalidate: 60 });
}

export async function fetchOpportunities(params: {
  q?: string;
  category?: string;
  format?: string;
  lifecycle_status?: string;
  sort?: OpportunitySort;
  deadline_before?: string;
  is_free?: boolean;
  has_funding?: boolean;
  limit?: number;
  offset?: number;
}): Promise<ApiResult<PaginatedOpportunities>> {
  const qs = new URLSearchParams();
  if (params.q && params.q.trim()) qs.set("q", params.q.trim());
  if (params.category) qs.set("category", params.category);
  if (params.format) qs.set("format", params.format);
  if (params.lifecycle_status) qs.set("lifecycle_status", params.lifecycle_status);
  if (params.sort) qs.set("sort", params.sort);
  if (params.deadline_before) qs.set("deadline_before", params.deadline_before);
  if (typeof params.is_free === "boolean") qs.set("is_free", String(params.is_free));
  if (typeof params.has_funding === "boolean") qs.set("has_funding", String(params.has_funding));
  qs.set("limit", String(params.limit ?? 20));
  qs.set("offset", String(params.offset ?? 0));

  const endpoint = params.q && params.q.trim() ? "/api/v1/search" : "/api/v1/opportunities";
  return apiRequest<PaginatedOpportunities>(`${endpoint}?${qs.toString()}`);
}

export async function fetchOpportunityBySlug(
  slug: string,
): Promise<ApiResult<OpportunityDetail | null>> {
  const result = await apiRequest<OpportunityDetail>(
    `/api/v1/opportunities/${encodeURIComponent(slug)}`,
  );
  if (!result.ok && result.status === 404) {
    return { ok: true, data: null };
  }
  return result;
}

// ---------- Profile Endpoints ----------

export async function fetchMyProfile(): Promise<ApiResult<UserProfile>> {
  return apiRequest<UserProfile>("/api/v1/me/profile", { requireAuth: true });
}

export async function updateMyProfile(payload: UserProfilePayload): Promise<ApiResult<UserProfile>> {
  return apiRequest<UserProfile>("/api/v1/me/profile", {
    method: "PUT",
    requireAuth: true,
    body: JSON.stringify(payload),
  });
}

// ---------- Saved Opportunities & Collections ----------

export async function fetchSavedOpportunities(): Promise<ApiResult<SavedOpportunityItem[]>> {
  return apiRequest<SavedOpportunityItem[]>("/api/v1/me/saved", { requireAuth: true });
}

export async function saveOpportunity(opportunityId: string): Promise<ApiResult<SavedOpportunityItem>> {
  return apiRequest<SavedOpportunityItem>("/api/v1/me/saved", {
    method: "POST",
    requireAuth: true,
    body: JSON.stringify({ opportunity_id: opportunityId }),
  });
}

export async function unsaveOpportunity(opportunityId: string): Promise<ApiResult<void>> {
  return apiRequest<void>(`/api/v1/me/saved/${encodeURIComponent(opportunityId)}`, {
    method: "DELETE",
    requireAuth: true,
  });
}

export async function fetchCollections(): Promise<ApiResult<OpportunityCollection[]>> {
  return apiRequest<OpportunityCollection[]>("/api/v1/me/collections", { requireAuth: true });
}

export async function createCollection(payload: {
  name: string;
  description?: string | null;
}): Promise<ApiResult<OpportunityCollection>> {
  return apiRequest<OpportunityCollection>("/api/v1/me/collections", {
    method: "POST",
    requireAuth: true,
    body: JSON.stringify(payload),
  });
}

export async function addCollectionItem(
  collectionId: string,
  opportunityId: string,
): Promise<ApiResult<unknown>> {
  return apiRequest(`/api/v1/me/collections/${encodeURIComponent(collectionId)}/items`, {
    method: "POST",
    requireAuth: true,
    body: JSON.stringify({ opportunity_id: opportunityId }),
  });
}

export async function removeCollectionItem(
  collectionId: string,
  opportunityId: string,
): Promise<ApiResult<void>> {
  return apiRequest<void>(
    `/api/v1/me/collections/${encodeURIComponent(collectionId)}/items/${encodeURIComponent(opportunityId)}`,
    {
      method: "DELETE",
      requireAuth: true,
    },
  );
}

// ---------- Saved Searches ----------

export async function fetchSavedSearches(): Promise<ApiResult<SavedSearch[]>> {
  return apiRequest<SavedSearch[]>("/api/v1/me/saved-searches", { requireAuth: true });
}

export async function deleteSavedSearch(id: string): Promise<ApiResult<void>> {
  return apiRequest<void>(`/api/v1/me/saved-searches/${encodeURIComponent(id)}`, {
    method: "DELETE",
    requireAuth: true,
  });
}

// ---------- Application Tracker ----------

export async function fetchApplications(): Promise<ApiResult<TrackedApplication[]>> {
  return apiRequest<TrackedApplication[]>("/api/v1/me/applications", { requireAuth: true });
}

export async function createApplication(payload: {
  opportunity_id: string;
  track_status?: ApplicationStatus;
  personal_note?: string | null;
  personal_deadline_at?: string | null;
  application_url?: string | null;
}): Promise<ApiResult<TrackedApplication>> {
  return apiRequest<TrackedApplication>("/api/v1/me/applications", {
    method: "POST",
    requireAuth: true,
    body: JSON.stringify(payload),
  });
}

export async function updateApplication(
  id: string,
  payload: {
    track_status?: ApplicationStatus;
    personal_note?: string | null;
    applied_at?: string | null;
    personal_deadline_at?: string | null;
    application_url?: string | null;
    status_note?: string | null;
  },
): Promise<ApiResult<TrackedApplication>> {
  return apiRequest<TrackedApplication>(`/api/v1/me/applications/${encodeURIComponent(id)}`, {
    method: "PATCH",
    requireAuth: true,
    body: JSON.stringify(payload),
  });
}

export async function removeApplication(id: string): Promise<ApiResult<void>> {
  return apiRequest<void>(`/api/v1/me/applications/${encodeURIComponent(id)}`, {
    method: "DELETE",
    requireAuth: true,
  });
}

export async function fetchApplicationHistory(
  id: string,
): Promise<ApiResult<ApplicationStatusHistoryItem[]>> {
  return apiRequest<ApplicationStatusHistoryItem[]>(
    `/api/v1/me/applications/${encodeURIComponent(id)}/history`,
    { requireAuth: true },
  );
}

// ---------- Notifications & Preferences ----------

export async function fetchNotifications(): Promise<ApiResult<NotificationItem[]>> {
  const res = await apiRequest<NotificationListResponse | NotificationItem[]>(
    "/api/v1/me/notifications",
    { requireAuth: true },
  );
  if (!res.ok) return res;
  return {
    ok: true,
    data: Array.isArray(res.data) ? res.data : (res.data.items ?? []),
  };
}

export async function markNotificationRead(id: string): Promise<ApiResult<NotificationItem>> {
  return apiRequest<NotificationItem>(`/api/v1/me/notifications/${encodeURIComponent(id)}/read`, {
    method: "POST",
    requireAuth: true,
  });
}

export async function fetchNotificationPreferences(): Promise<ApiResult<NotificationPreference>> {
  return apiRequest<NotificationPreference>("/api/v1/me/notification-preferences", {
    requireAuth: true,
  });
}

export async function updateNotificationPreferences(
  payload: Partial<NotificationPreference>,
): Promise<ApiResult<NotificationPreference>> {
  return apiRequest<NotificationPreference>("/api/v1/me/notification-preferences", {
    method: "PUT",
    requireAuth: true,
    body: JSON.stringify(payload),
  });
}

// ---------- Calendar ----------

export async function fetchCalendarEvents(params?: {
  month?: string;
}): Promise<ApiResult<CalendarEvent[]>> {
  const qs = new URLSearchParams();
  if (params?.month) qs.set("month", params.month);
  const query = qs.toString();
  const res = await apiRequest<CalendarResponse | CalendarEvent[]>(
    `/api/v1/me/calendar${query ? `?${query}` : ""}`,
    { requireAuth: true },
  );
  if (!res.ok) return res;
  return {
    ok: true,
    data: Array.isArray(res.data) ? res.data : (res.data.items ?? []),
  };
}

// ---------- Honest Formatting Helpers ----------

export function formatNullableDate(
  iso: string | null | undefined,
  options?: { locale?: string; timeZone?: string },
): string {
  if (!iso) return "Not specified";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Not specified";
  const locale = options?.locale ?? "en-US";
  const timeZone = options?.timeZone ?? "UTC";
  try {
    return new Intl.DateTimeFormat(locale, {
      dateStyle: "medium",
      timeZone,
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat("en-US", {
      dateStyle: "medium",
      timeZone: "UTC",
    }).format(date);
  }
}

export function formatNullableDateTime(
  iso: string | null | undefined,
  options?: { locale?: string; timeZone?: string },
): string {
  if (!iso) return "Not specified";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Not specified";
  const locale = options?.locale ?? "en-US";
  const timeZone = options?.timeZone ?? "UTC";
  try {
    const formatted = new Intl.DateTimeFormat(locale, {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone,
    }).format(date);
    return `${formatted} ${timeZone}`;
  } catch {
    return (
      new Intl.DateTimeFormat("en-US", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "UTC",
      }).format(date) + " UTC"
    );
  }
}

export function isDeadlinePast(iso: string | null | undefined): boolean {
  if (!iso) return false;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return false;
  return date.getTime() < Date.now();
}

export function formatReward(
  rewardSummary: string | null | undefined,
  rewardAmount: string | null | undefined,
  rewardCurrency: string | null | undefined,
  options?: { locale?: string },
): string {
  if (rewardSummary && rewardSummary.trim()) return rewardSummary.trim();
  if (rewardAmount && rewardAmount.trim()) {
    const num = Number(rewardAmount);
    const locale = options?.locale ?? "en-US";
    if (!Number.isNaN(num) && rewardCurrency && /^[A-Z]{3}$/.test(rewardCurrency)) {
      try {
        return new Intl.NumberFormat(locale, {
          style: "currency",
          currency: rewardCurrency,
        }).format(num);
      } catch {
        // Fallback to literal currency code + raw amount
      }
    }
    return `${rewardCurrency ? `${rewardCurrency} ` : ""}${rewardAmount}`.trim();
  }
  return "Not specified";
}

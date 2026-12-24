"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Bell, Check, SlidersHorizontal } from "lucide-react";

import { AuthBanner, SessionTokenIndicator } from "@/components/AuthBanner";
import {
  fetchNotificationPreferences,
  fetchNotifications,
  formatNullableDateTime,
  markNotificationRead,
  updateNotificationPreferences,
} from "@/lib/api";
import type { NotificationItem, NotificationPreference } from "@/lib/types";

export default function NotificationsPage() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [prefs, setPrefs] = useState<NotificationPreference>({
    in_app_enabled: true,
    saved_search_alerts: true,
    deadline_reminders: true,
    reminder_days_before: 3,
  });
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAuthRequired(false);

    const [notifRes, prefRes] = await Promise.all([
      fetchNotifications(),
      fetchNotificationPreferences(),
    ]);

    if (
      (!notifRes.ok && notifRes.status === 401) ||
      (!prefRes.ok && prefRes.status === 401)
    ) {
      setAuthRequired(true);
      setLoading(false);
      return;
    }

    if (notifRes.ok) {
      setItems(Array.isArray(notifRes.data) ? notifRes.data : []);
    } else {
      setError(notifRes.error);
    }

    if (prefRes.ok && prefRes.data) {
      setPrefs(prefRes.data);
    }

    setLoading(false);
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleMarkRead = async (id: string) => {
    setError(null);
    const res = await markNotificationRead(id);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setItems((prev) => prev.map((it) => (it.id === id ? { ...it, is_read: true } : it)));
  };

  const handleSavePrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingPrefs(true);
    setError(null);
    setFeedback(null);

    const res = await updateNotificationPreferences(prefs);
    setSavingPrefs(false);

    if (!res.ok) {
      if (res.status === 401) setAuthRequired(true);
      else setError(res.error);
      return;
    }
    setPrefs(res.data);
    setFeedback("Notification preferences saved.");
  };

  if (loading) {
    return (
      <div className="space-y-4" role="status" aria-live="polite">
        <div className="h-24 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        <div className="h-48 animate-pulse rounded-2xl border border-slate-200 bg-white" />
      </div>
    );
  }

  if (authRequired) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Notifications</h1>
        <AuthBanner
          title="Sign in to view your notifications"
          message="In-app deadline reminders, saved search alerts, and status changes are private to your account."
          onTokenChange={() => void loadData()}
        />
      </div>
    );
  }

  const visibleItems = unreadOnly ? items.filter((n) => !n.is_read) : items;

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900">
            <Bell className="h-6 w-6 text-brand-600" aria-hidden="true" />
            Notifications
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Manage in-app alerts, deadline changes, and saved search reminder preferences.
          </p>
        </div>
        <SessionTokenIndicator onCleared={() => void loadData()} />
      </header>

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

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Feed */}
        <section aria-labelledby="feed-heading" className="space-y-4 lg:col-span-2">
          <div className="flex items-center justify-between">
            <h2 id="feed-heading" className="text-lg font-semibold text-slate-900">
              Inbox ({visibleItems.length})
            </h2>
            <label className="inline-flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={unreadOnly}
                onChange={(e) => setUnreadOnly(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-brand-600"
              />
              Unread only
            </label>
          </div>

          {visibleItems.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
              <p className="text-sm font-medium text-slate-700">No notifications to display.</p>
              <p className="mt-1 text-xs text-slate-500">
                Alerts appear here when deadlines approach, opportunities change, or saved searches
                match verified listings.
              </p>
            </div>
          ) : (
            <ul className="space-y-3">
              {visibleItems.map((n) => (
                <li
                  key={n.id}
                  className={`rounded-xl border p-4 ${
                    n.is_read
                      ? "border-slate-200 bg-white"
                      : "border-brand-100 bg-brand-50/40"
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium capitalize text-slate-600">
                        {n.notification_type.replace(/_/g, " ")}
                      </span>
                      <h3 className="mt-1.5 text-sm font-semibold text-slate-900">{n.title}</h3>
                      <p className="mt-1 text-xs text-slate-600">{n.body}</p>
                      <p className="mt-2 text-[11px] text-slate-400">
                        {formatNullableDateTime(n.created_at)}
                      </p>
                    </div>
                    {!n.is_read ? (
                      <button
                        type="button"
                        onClick={() => void handleMarkRead(n.id)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Check className="h-3.5 w-3.5" aria-hidden="true" />
                        Mark read
                      </button>
                    ) : (
                      <span className="text-xs text-slate-400">Read</span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Preferences */}
        <section aria-labelledby="prefs-heading" className="space-y-4">
          <h2
            id="prefs-heading"
            className="flex items-center gap-2 text-lg font-semibold text-slate-900"
          >
            <SlidersHorizontal className="h-4 w-4 text-brand-600" aria-hidden="true" />
            Preferences
          </h2>

          <form
            onSubmit={handleSavePrefs}
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5"
          >
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={prefs.in_app_enabled}
                onChange={(e) => setPrefs((p) => ({ ...p, in_app_enabled: e.target.checked }))}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600"
              />
              <span>
                <span className="block font-medium text-slate-900">In-app notifications</span>
                <span className="block text-xs text-slate-500">
                  Receive updates inside OpportunityOS.
                </span>
              </span>
            </label>

            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={prefs.saved_search_alerts}
                onChange={(e) =>
                  setPrefs((p) => ({ ...p, saved_search_alerts: e.target.checked }))
                }
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600"
              />
              <span>
                <span className="block font-medium text-slate-900">Saved search alerts</span>
                <span className="block text-xs text-slate-500">
                  Notify when new verified listings match saved queries.
                </span>
              </span>
            </label>

            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={prefs.deadline_reminders}
                onChange={(e) =>
                  setPrefs((p) => ({ ...p, deadline_reminders: e.target.checked }))
                }
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-brand-600"
              />
              <span>
                <span className="block font-medium text-slate-900">Deadline reminders</span>
                <span className="block text-xs text-slate-500">
                  Alert before known deadlines on saved or tracked opportunities.
                </span>
              </span>
            </label>

            <div>
              <label
                htmlFor="reminder-days"
                className="mb-1 block text-xs font-medium text-slate-600"
              >
                Remind days before deadline
              </label>
              <input
                id="reminder-days"
                type="number"
                min={1}
                max={30}
                value={prefs.reminder_days_before}
                onChange={(e) =>
                  setPrefs((p) => ({
                    ...p,
                    reminder_days_before: Math.max(1, Math.min(30, Number(e.target.value) || 3)),
                  }))
                }
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
              />
            </div>

            <button
              type="submit"
              disabled={savingPrefs}
              className="w-full rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
            >
              {savingPrefs ? "Saving..." : "Save preferences"}
            </button>
          </form>
        </section>
      </div>
    </div>
  );
}

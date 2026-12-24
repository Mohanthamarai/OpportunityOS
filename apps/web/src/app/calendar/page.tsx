"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Calendar as CalendarIcon,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";

import { AuthBanner, SessionTokenIndicator } from "@/components/AuthBanner";
import { fetchCalendarEvents, formatNullableDate } from "@/lib/api";
import type { CalendarEvent } from "@/lib/types";

function monthKey(date: Date): string {
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, "0");
  return `${y}-${m}`;
}

export default function CalendarPage() {
  const [currentMonth, setCurrentMonth] = useState<Date>(() => {
    const now = new Date();
    return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1));
  });
  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const key = monthKey(currentMonth);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAuthRequired(false);

    const res = await fetchCalendarEvents({ month: key });
    if (!res.ok) {
      if (res.status === 401) {
        setAuthRequired(true);
      } else {
        setError(res.error);
      }
      setLoading(false);
      return;
    }
    setEvents(Array.isArray(res.data) ? res.data : []);
    setLoading(false);
  }, [key]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const monthLabel = useMemo(
    () =>
      new Intl.DateTimeFormat("en-US", {
        month: "long",
        year: "numeric",
        timeZone: "UTC",
      }).format(currentMonth),
    [currentMonth],
  );

  const daysInMonth = useMemo(() => {
    const year = currentMonth.getUTCFullYear();
    const month = currentMonth.getUTCMonth();
    const firstWeekday = new Date(Date.UTC(year, month, 1)).getUTCDay();
    const totalDays = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    return { year, month, firstWeekday, totalDays };
  }, [currentMonth]);

  const eventsByDay = useMemo(() => {
    const map = new Map<string, CalendarEvent[]>();
    for (const ev of events) {
      const dateStr = (ev.event_at || "").slice(0, 10);
      if (!dateStr) continue;
      const list = map.get(dateStr) ?? [];
      list.push(ev);
      map.set(dateStr, list);
    }
    return map;
  }, [events]);

  const prevMonth = () =>
    setCurrentMonth((d) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - 1, 1)));
  const nextMonth = () =>
    setCurrentMonth((d) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1)));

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
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Calendar</h1>
        <AuthBanner
          title="Sign in to view your opportunity calendar"
          message="Your calendar combines verified organizer dates with your personal deadlines and reminders. Opportunities with unknown dates are never fabricated."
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
            <CalendarIcon className="h-6 w-6 text-brand-600" aria-hidden="true" />
            Calendar
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Distinguishes official organizer dates from personal reminders. NULL dates are never
            invented.
          </p>
        </div>
        <SessionTokenIndicator onCleared={() => void loadData()} />
      </header>

      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-4 py-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={prevMonth}
            aria-label="Previous month"
            className="rounded-lg border border-slate-200 p-1.5 text-slate-700 hover:bg-slate-50"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <span className="min-w-[140px] text-center text-sm font-semibold text-slate-900">
            {monthLabel} (UTC)
          </span>
          <button
            type="button"
            onClick={nextMonth}
            aria-label="Next month"
            className="rounded-lg border border-slate-200 p-1.5 text-slate-700 hover:bg-slate-50"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex items-center gap-4 text-xs">
          <span className="inline-flex items-center gap-1.5 text-slate-700">
            <span className="h-2.5 w-2.5 rounded-full bg-brand-600" aria-hidden="true" />
            Organizer date
          </span>
          <span className="inline-flex items-center gap-1.5 text-slate-700">
            <span className="h-2.5 w-2.5 rounded-full bg-amber-500" aria-hidden="true" />
            Personal deadline / reminder
          </span>
        </div>
      </div>

      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
          <span>{error}</span>
        </div>
      ) : null}

      {/* Monthly Grid */}
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <div className="grid min-w-[640px] grid-cols-7 border-b border-slate-200 bg-slate-50 text-center text-xs font-semibold text-slate-600">
          {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => (
            <div key={d} className="py-2">
              {d}
            </div>
          ))}
        </div>
        <div className="grid min-w-[640px] grid-cols-7 divide-x divide-y divide-slate-100">
          {Array.from({ length: daysInMonth.firstWeekday }).map((_, idx) => (
            <div key={`pad-${idx}`} className="min-h-[96px] bg-slate-50/50 p-2" />
          ))}
          {Array.from({ length: daysInMonth.totalDays }).map((_, idx) => {
            const dayNum = idx + 1;
            const dateStr = `${daysInMonth.year}-${String(daysInMonth.month + 1).padStart(2, "0")}-${String(dayNum).padStart(2, "0")}`;
            const dayEvents = eventsByDay.get(dateStr) ?? [];
            return (
              <div key={dateStr} className="min-h-[96px] p-2">
                <div className="text-xs font-medium text-slate-500">{dayNum}</div>
                <div className="mt-1 space-y-1">
                  {dayEvents.map((ev) => (
                    <div
                      key={ev.id}
                      className={`truncate rounded px-1.5 py-0.5 text-[11px] font-medium ${
                        ev.event_source === "organizer"
                          ? "bg-brand-50 text-brand-700"
                          : "bg-amber-50 text-amber-800"
                      }`}
                      title={`${ev.title} (${ev.event_source})`}
                    >
                      {ev.opportunity_slug ? (
                        <Link
                          href={`/opportunities/${encodeURIComponent(ev.opportunity_slug)}`}
                          className="hover:underline"
                        >
                          {ev.title}
                        </Link>
                      ) : (
                        ev.title
                      )}
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Upcoming List */}
      <section aria-labelledby="upcoming-heading" className="space-y-3">
        <h2 id="upcoming-heading" className="text-lg font-semibold text-slate-900">
          Scheduled events ({events.length})
        </h2>
        {events.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
            No organizer dates or personal reminders scheduled for {monthLabel}.
          </p>
        ) : (
          <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white">
            {events.map((ev) => (
              <li
                key={ev.id}
                className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-sm"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-md px-2 py-0.5 text-xs font-medium ${
                        ev.event_source === "organizer"
                          ? "bg-brand-50 text-brand-700"
                          : "bg-amber-50 text-amber-800"
                      }`}
                    >
                      {ev.event_source === "organizer" ? "Organizer date" : "Personal reminder"}
                    </span>
                    <span className="font-medium text-slate-900">
                      {ev.opportunity_slug ? (
                        <Link
                          href={`/opportunities/${encodeURIComponent(ev.opportunity_slug)}`}
                          className="hover:text-brand-700 hover:underline"
                        >
                          {ev.title}
                        </Link>
                      ) : (
                        ev.title
                      )}
                    </span>
                  </div>
                  {ev.lifecycle_status ? (
                    <p className="text-xs capitalize text-slate-500">
                      Status: {ev.lifecycle_status.replace(/_/g, " ")}
                    </p>
                  ) : null}
                </div>
                <div className="text-right text-xs text-slate-500">
                  <p className="font-medium text-slate-700">{formatNullableDate(ev.event_at)}</p>
                  {ev.timezone_hint ? <p>{ev.timezone_hint}</p> : null}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

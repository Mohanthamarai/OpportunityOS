"use client";

import { useState } from "react";
import { Bookmark, Check, ClipboardPlus } from "lucide-react";
import { createApplication, saveOpportunity } from "@/lib/api";

export function OpportunityActions({
  opportunityId,
  applicationUrl,
}: {
  opportunityId: string;
  applicationUrl: string | null;
}) {
  const [savedState, setSavedState] = useState<"idle" | "saving" | "saved" | "auth" | "error">("idle");
  const [trackState, setTrackState] = useState<"idle" | "saving" | "tracked" | "auth" | "error">("idle");
  const [feedback, setFeedback] = useState<string | null>(null);

  const handleSave = async () => {
    setSavedState("saving");
    setFeedback(null);
    const res = await saveOpportunity(opportunityId);
    if (res.ok) {
      setSavedState("saved");
      setFeedback("Saved to your bookmarks.");
    } else if (res.status === 401) {
      setSavedState("auth");
      setFeedback("Sign in required to save opportunities. Visit Saved or Profile to connect a session.");
    } else {
      setSavedState("error");
      setFeedback(res.error);
    }
  };

  const handleTrack = async () => {
    setTrackState("saving");
    setFeedback(null);
    const res = await createApplication({
      opportunity_id: opportunityId,
      track_status: "preparing",
      application_url: applicationUrl,
    });
    if (res.ok) {
      setTrackState("tracked");
      setFeedback("Added to My Applications tracker (internal status only — does not submit externally).");
    } else if (res.status === 401) {
      setTrackState("auth");
      setFeedback("Sign in required to track applications. Visit My Applications or Profile to connect a session.");
    } else {
      setTrackState("error");
      setFeedback(res.error);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={handleSave}
          disabled={savedState === "saving" || savedState === "saved"}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-2 text-sm font-medium transition ${
            savedState === "saved"
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
          }`}
        >
          {savedState === "saved" ? (
            <Check className="h-4 w-4" aria-hidden="true" />
          ) : (
            <Bookmark className="h-4 w-4" aria-hidden="true" />
          )}
          {savedState === "saved" ? "Saved" : savedState === "saving" ? "Saving..." : "Save"}
        </button>

        <button
          type="button"
          onClick={handleTrack}
          disabled={trackState === "saving" || trackState === "tracked"}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-2 text-sm font-medium transition ${
            trackState === "tracked"
              ? "border-brand-200 bg-brand-50 text-brand-700"
              : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
          }`}
        >
          {trackState === "tracked" ? (
            <Check className="h-4 w-4" aria-hidden="true" />
          ) : (
            <ClipboardPlus className="h-4 w-4" aria-hidden="true" />
          )}
          {trackState === "tracked"
            ? "Tracking"
            : trackState === "saving"
              ? "Adding..."
              : "Track application"}
        </button>
      </div>

      {feedback ? (
        <p
          role="status"
          className={`text-xs ${
            savedState === "error" || trackState === "error"
              ? "text-rose-700"
              : savedState === "auth" || trackState === "auth"
                ? "text-amber-800"
                : "text-emerald-700"
          }`}
        >
          {feedback}
        </p>
      ) : null}
    </div>
  );
}

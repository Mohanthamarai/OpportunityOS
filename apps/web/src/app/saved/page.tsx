"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  FolderPlus,
  Folders,
  Trash2,
} from "lucide-react";

import { AuthBanner, SessionTokenIndicator } from "@/components/AuthBanner";
import { LifecycleBadge, VerificationBadge } from "@/components/StatusBadge";
import {
  addCollectionItem,
  createCollection,
  fetchCollections,
  fetchSavedOpportunities,
  formatNullableDate,
  removeCollectionItem,
  unsaveOpportunity,
} from "@/lib/api";
import type { OpportunityCollection, SavedOpportunityItem } from "@/lib/types";

export default function SavedPage() {
  const [saved, setSaved] = useState<SavedOpportunityItem[]>([]);
  const [collections, setCollections] = useState<OpportunityCollection[]>([]);
  const [loading, setLoading] = useState(true);
  const [authRequired, setAuthRequired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const [newCollectionName, setNewCollectionName] = useState("");
  const [newCollectionDesc, setNewCollectionDesc] = useState("");
  const [creating, setCreating] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    setAuthRequired(false);

    const [savedRes, colRes] = await Promise.all([
      fetchSavedOpportunities(),
      fetchCollections(),
    ]);

    if (
      (!savedRes.ok && savedRes.status === 401) ||
      (!colRes.ok && colRes.status === 401)
    ) {
      setAuthRequired(true);
      setLoading(false);
      return;
    }

    if (!savedRes.ok) {
      setError(savedRes.error);
    } else {
      setSaved(Array.isArray(savedRes.data) ? savedRes.data : []);
    }

    if (!colRes.ok && !error) {
      setError(colRes.error);
    } else if (colRes.ok) {
      setCollections(Array.isArray(colRes.data) ? colRes.data : []);
    }

    setLoading(false);
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleUnsave = async (opportunityId: string) => {
    setActionMsg(null);
    const res = await unsaveOpportunity(opportunityId);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setSaved((prev) => prev.filter((item) => item.opportunity_id !== opportunityId));
    setActionMsg("Removed from saved opportunities.");
  };

  const handleCreateCollection = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newCollectionName.trim()) return;
    setCreating(true);
    setActionMsg(null);
    setError(null);

    const res = await createCollection({
      name: newCollectionName.trim(),
      description: newCollectionDesc.trim() || null,
    });
    setCreating(false);

    if (!res.ok) {
      if (res.status === 401) {
        setAuthRequired(true);
      } else {
        setError(res.error);
      }
      return;
    }

    setNewCollectionName("");
    setNewCollectionDesc("");
    setActionMsg(`Collection "${res.data.name}" created.`);
    await loadData();
  };

  const handleAddToCollection = async (collectionId: string, opportunityId: string) => {
    if (!collectionId) return;
    setActionMsg(null);
    const res = await addCollectionItem(collectionId, opportunityId);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setActionMsg("Added opportunity to collection.");
    await loadData();
  };

  const handleRemoveFromCollection = async (collectionId: string, opportunityId: string) => {
    setActionMsg(null);
    const res = await removeCollectionItem(collectionId, opportunityId);
    if (!res.ok) {
      setError(res.error);
      return;
    }
    setActionMsg("Removed opportunity from collection.");
    await loadData();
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
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Saved & Collections</h1>
        <AuthBanner
          title="Sign in to view your saved opportunities"
          message="Your bookmarks and custom collections are private. Connect your session token to manage saved listings."
          onTokenChange={() => void loadData()}
        />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900">
            <Bookmark className="h-6 w-6 text-brand-600" aria-hidden="true" />
            Saved & Collections
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Organize bookmarked verified opportunities into custom personal collections.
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

      {actionMsg ? (
        <p
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-800"
        >
          {actionMsg}
        </p>
      ) : null}

      {/* Saved Opportunities */}
      <section aria-labelledby="saved-heading" className="space-y-4">
        <h2 id="saved-heading" className="text-lg font-semibold text-slate-900">
          Saved opportunities ({saved.length})
        </h2>

        {saved.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
            <p className="text-sm font-medium text-slate-700">No saved opportunities yet.</p>
            <p className="mt-1 text-xs text-slate-500">
              Browse verified listings on Discover and click Save to bookmark them here.
            </p>
            <Link
              href="/"
              className="mt-4 inline-flex rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-700"
            >
              Browse Discover
            </Link>
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {saved.map((item) => {
              const opp = item.opportunity;
              const title = opp?.title ?? item.title ?? "Saved opportunity";
              const slug = opp?.canonical_slug ?? item.canonical_slug;
              const deadline = opp?.deadline_at ?? item.deadline_at ?? null;
              const org = opp?.organization_name ?? item.organization_name ?? "Not specified";
              const verification = opp?.verification_status ?? item.verification_status ?? "verified";
              const lifecycle = opp?.lifecycle_status ?? item.lifecycle_status ?? "open";

              return (
                <article
                  key={item.id ?? item.opportunity_id}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5"
                >
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <VerificationBadge status={verification} />
                      <LifecycleBadge status={lifecycle} deadlineAt={deadline} />
                    </div>
                    <h3 className="mt-2.5 text-base font-semibold text-slate-900">
                      {slug ? (
                        <Link
                          href={`/opportunities/${encodeURIComponent(slug)}`}
                          className="hover:text-brand-700 hover:underline"
                        >
                          {title}
                        </Link>
                      ) : (
                        title
                      )}
                    </h3>
                    <p className="mt-1 text-xs text-slate-500">Organizer: {org}</p>
                    <p className="mt-1 text-xs text-slate-500">
                      Deadline: {formatNullableDate(deadline)}
                    </p>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    {collections.length > 0 ? (
                      <select
                        aria-label={`Add ${title} to collection`}
                        defaultValue=""
                        onChange={(e) => {
                          void handleAddToCollection(e.target.value, item.opportunity_id);
                          e.target.value = "";
                        }}
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-700 outline-none focus:border-brand-600"
                      >
                        <option value="">Add to collection...</option>
                        {collections.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="text-xs text-slate-400">Create a collection below</span>
                    )}

                    <button
                      type="button"
                      onClick={() => void handleUnsave(item.opportunity_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Remove
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Custom Collections */}
      <section aria-labelledby="collections-heading" className="space-y-4">
        <h2
          id="collections-heading"
          className="flex items-center gap-2 text-lg font-semibold text-slate-900"
        >
          <Folders className="h-5 w-5 text-brand-600" aria-hidden="true" />
          Collections ({collections.length})
        </h2>

        <form
          onSubmit={handleCreateCollection}
          className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-3"
        >
          <div>
            <label htmlFor="collection-name" className="sr-only">
              Collection name
            </label>
            <input
              id="collection-name"
              type="text"
              required
              value={newCollectionName}
              onChange={(e) => setNewCollectionName(e.target.value)}
              placeholder="New collection name (e.g. Summer Fellowships)"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>
          <div>
            <label htmlFor="collection-desc" className="sr-only">
              Collection description
            </label>
            <input
              id="collection-desc"
              type="text"
              value={newCollectionDesc}
              onChange={(e) => setNewCollectionDesc(e.target.value)}
              placeholder="Optional description"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand-600"
            />
          </div>
          <button
            type="submit"
            disabled={creating}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <FolderPlus className="h-4 w-4" aria-hidden="true" />
            {creating ? "Creating..." : "Create collection"}
          </button>
        </form>

        {collections.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
            No custom collections created yet.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {collections.map((col) => (
              <div key={col.id} className="rounded-xl border border-slate-200 bg-white p-5">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-base font-semibold text-slate-900">{col.name}</h3>
                    {col.description ? (
                      <p className="mt-0.5 text-xs text-slate-500">{col.description}</p>
                    ) : null}
                  </div>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                    {col.items ? col.items.length : col.item_count ?? 0} items
                  </span>
                </div>

                {col.items && col.items.length > 0 ? (
                  <ul className="mt-4 space-y-2 border-t border-slate-100 pt-3 text-xs">
                    {col.items.map((ci) => (
                      <li
                        key={ci.id ?? ci.opportunity_id}
                        className="flex items-center justify-between gap-2"
                      >
                        <span className="truncate font-medium text-slate-800">
                          {ci.opportunity?.canonical_slug ? (
                            <Link
                              href={`/opportunities/${encodeURIComponent(ci.opportunity.canonical_slug)}`}
                              className="hover:text-brand-600 hover:underline"
                            >
                              {ci.opportunity.title}
                            </Link>
                          ) : (
                            ci.opportunity?.title ?? ci.opportunity_id
                          )}
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleRemoveFromCollection(col.id, ci.opportunity_id)}
                          className="text-rose-600 hover:underline"
                        >
                          Remove
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-3 text-xs text-slate-400">No items in this collection yet.</p>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

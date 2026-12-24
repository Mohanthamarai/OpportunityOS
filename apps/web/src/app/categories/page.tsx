import Link from "next/link";
import { AlertTriangle, ArrowRight, LayoutGrid } from "lucide-react";

import { fetchCategories } from "@/lib/api";

export default async function CategoriesPage() {
  const result = await fetchCategories();
  const categories = result.ok ? result.data : [];
  const totalPublished = categories.reduce((sum, cat) => sum + cat.published_count, 0);

  return (
    <div className="space-y-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
              <LayoutGrid className="h-6 w-6 text-brand-600" aria-hidden="true" />
              Categories
            </h1>
            <p className="mt-2 max-w-2xl text-sm text-slate-600">
              Browse all 15 canonical OpportunityOS tracks. Counts reflect only published,
              verified listings currently available from the API.
            </p>
          </div>
          {result.ok ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-right">
              <p className="text-xs font-medium uppercase text-slate-500">Published total</p>
              <p className="mt-0.5 text-2xl font-bold text-slate-900">{totalPublished}</p>
            </div>
          ) : null}
        </div>
      </header>

      {!result.ok ? (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-rose-900"
        >
          <AlertTriangle className="mx-auto h-6 w-6 text-rose-600" aria-hidden="true" />
          <p className="mt-2 text-sm font-semibold">Unable to load categories</p>
          <p className="mt-1 text-xs text-rose-700">{result.error}</p>
        </div>
      ) : categories.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <p className="text-sm font-medium text-slate-700">No active categories found.</p>
          <p className="mt-1 text-xs text-slate-500">
            Run the category seed script to populate the 15 canonical OpportunityOS categories.
          </p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {categories.map((cat) => (
            <Link
              key={cat.id}
              href={`/?category=${encodeURIComponent(cat.slug)}`}
              className="group flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 transition hover:border-brand-600 hover:shadow-sm"
            >
              <div>
                <div className="flex items-start justify-between gap-3">
                  <h2 className="text-base font-semibold text-slate-900 group-hover:text-brand-700">
                    {cat.name_en}
                  </h2>
                  <span className="shrink-0 rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
                    {cat.published_count}
                  </span>
                </div>
                <p className="mt-2 text-sm text-slate-600">
                  {cat.description_en ?? "No description specified."}
                </p>
              </div>
              <div className="mt-4 flex items-center gap-1 text-xs font-medium text-brand-600">
                <span>Explore {cat.name_en.toLowerCase()}</span>
                <ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5" aria-hidden="true" />
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

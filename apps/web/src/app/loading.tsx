export default function Loading() {
  return (
    <div className="space-y-6" role="status" aria-live="polite">
      <div className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white p-6" />
      <div className="flex flex-wrap gap-2">
        {Array.from({ length: 8 }).map((_, idx) => (
          <div key={idx} className="h-7 w-24 animate-pulse rounded-full bg-slate-200" />
        ))}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {Array.from({ length: 4 }).map((_, idx) => (
          <div key={idx} className="h-36 animate-pulse rounded-xl border border-slate-200 bg-white" />
        ))}
      </div>
    </div>
  );
}

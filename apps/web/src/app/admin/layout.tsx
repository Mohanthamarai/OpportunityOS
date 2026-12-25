"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart3,
  Bot,
  CheckSquare,
  Database,
  FileSearch,
  HeartPulse,
  LayoutDashboard,
  Shield,
  Users,
} from "lucide-react";

const NAV_GROUPS = [
  {
    label: "Operations",
    items: [
      { href: "/admin", label: "Overview", icon: LayoutDashboard },
      { href: "/admin/reviews", label: "Review Center", icon: CheckSquare },
      { href: "/admin/organizers", label: "Organizers", icon: Users },
      { href: "/admin/sources", label: "Source Operations", icon: Database },
      { href: "/admin/runs", label: "Ingestion Runs", icon: Activity },
      { href: "/admin/ai", label: "AI Operations", icon: Bot },
    ],
  },
  {
    label: "Governance",
    items: [
      { href: "/admin/opportunities", label: "Opportunities", icon: FileSearch },
      { href: "/admin/analytics", label: "Analytics", icon: BarChart3 },
      { href: "/admin/users", label: "User Management", icon: Users },
      { href: "/admin/audit", label: "Audit & Security", icon: Shield },
      { href: "/admin/health", label: "System Health", icon: HeartPulse },
    ],
  },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="flex flex-col gap-6 lg:flex-row">
      <aside className="w-full shrink-0 lg:w-60">
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="mb-3 border-b border-slate-100 px-2 pb-2">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Control Center
            </p>
            <p className="text-[11px] text-slate-400">
              RBAC enforced server-side
            </p>
          </div>
          <nav className="space-y-4">
            {NAV_GROUPS.map((group) => (
              <div key={group.label}>
                <p className="mb-1 px-2 text-[11px] font-medium uppercase tracking-wide text-slate-400">
                  {group.label}
                </p>
                <ul className="space-y-0.5">
                  {group.items.map((item) => {
                    const active = pathname === item.href;
                    const Icon = item.icon;
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          className={`flex items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium transition ${
                            active
                              ? "bg-brand-50 text-brand-700"
                              : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                          }`}
                        >
                          <Icon className="h-3.5 w-3.5 shrink-0" />
                          <span>{item.label}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>
        </div>
      </aside>

      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

import Link from "next/link";
import type { ReactNode } from "react";

type AppShellProps = {
  children: ReactNode;
};

const navigationItems = [
  { href: "/", label: "Contracts" },
  { href: "/clients", label: "Clients" },
  { href: "/categories", label: "Categories" },
  { href: "/tags", label: "Tags" },
] as const;

function Brand() {
  return (
    <div className="flex items-center gap-3">
      <div className="flex size-10 items-center justify-center rounded-xl bg-slate-900 text-sm font-semibold text-white">
        CI
      </div>
      <div>
        <p className="text-sm font-semibold tracking-tight text-slate-950">
          Contract Intelligence
        </p>
        <p className="text-xs text-slate-500">Contract management</p>
      </div>
    </div>
  );
}

function NavigationLinks({ mobile = false }: { mobile?: boolean }) {
  return (
    <>
      {navigationItems.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className={
            mobile
              ? "shrink-0 rounded-lg px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-950"
              : "flex items-center rounded-lg px-3 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-950"
          }
        >
          {item.label}
        </Link>
      ))}
    </>
  );
}

export function AppShell({ children }: AppShellProps) {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-64 flex-col border-r border-slate-200 bg-white px-5 py-6 md:flex">
        <Brand />
        <nav aria-label="Primary navigation" className="mt-10 space-y-1">
          <NavigationLinks />
        </nav>
        <div className="mt-auto border-t border-slate-100 pt-4 text-xs leading-5 text-slate-500">
          Contract records and documents are managed in your workspace.
        </div>
      </aside>

      <div className="md:pl-64">
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto max-w-[1440px] px-4 sm:px-6 lg:px-8">
            <div className="flex min-h-16 items-center justify-between">
              <div className="md:hidden">
                <Brand />
              </div>
              <p className="hidden text-sm font-medium text-slate-600 md:block">
                Contract workspace
              </p>
              <span className="hidden text-xs text-slate-500 sm:block">
                Contract management
              </span>
            </div>
            <nav
              aria-label="Mobile navigation"
              className="flex gap-1 overflow-x-auto border-t border-slate-100 py-2 md:hidden"
            >
              <NavigationLinks mobile />
            </nav>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] px-4 py-7 pb-12 sm:px-6 sm:py-9 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}

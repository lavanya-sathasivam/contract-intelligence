import Link from "next/link";
import type { ReactNode } from "react";

type AppShellProps = {
  children: ReactNode;
};

const plannedItems = ["Clients", "Categories & tags"] as const;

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

function PlannedNavigation() {
  return (
    <>
      {plannedItems.map((item) => (
        <span
          key={item}
          aria-disabled="true"
          className="flex cursor-not-allowed items-center justify-between rounded-lg px-3 py-2.5 text-sm text-slate-400"
          title="Available in a later milestone"
        >
          <span>{item}</span>
          <span className="text-[10px] font-medium uppercase tracking-wide">
            Later
          </span>
        </span>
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
          <Link
            href="/"
            aria-current="page"
            className="flex items-center gap-3 rounded-lg bg-slate-100 px-3 py-2.5 text-sm font-semibold text-slate-950"
          >
            <span
              aria-hidden="true"
              className="size-2 rounded-full bg-slate-700"
            />
            Contracts
          </Link>
          <PlannedNavigation />
        </nav>
        <div className="mt-auto border-t border-slate-100 pt-4 text-xs leading-5 text-slate-500">
          Contract records and documents are managed in your workspace.
        </div>
      </aside>

      <div className="md:pl-64">
        <header className="border-b border-slate-200 bg-white">
          <div className="mx-auto flex min-h-16 max-w-[1440px] items-center justify-between px-4 sm:px-6 lg:px-8">
            <div className="md:hidden">
              <Brand />
            </div>
            <p className="hidden text-sm font-medium text-slate-600 md:block">
              Contract workspace
            </p>
            <nav
              aria-label="Mobile navigation"
              className="flex items-center gap-4 text-xs text-slate-500 md:hidden"
            >
              <Link
                href="/"
                aria-current="page"
                className="font-semibold text-slate-900"
              >
                Contracts
              </Link>
              <span aria-disabled="true" className="text-slate-400">
                Clients
              </span>
            </nav>
            <span className="hidden text-xs text-slate-500 sm:block">
              Contract management
            </span>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] px-4 py-7 pb-12 sm:px-6 sm:py-9 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}

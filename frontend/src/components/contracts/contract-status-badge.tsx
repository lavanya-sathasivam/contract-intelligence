import type { ContractStatus } from "@/lib/api/types";

const statusStyles: Record<ContractStatus, string> = {
  Draft: "bg-slate-100 text-slate-700 ring-slate-200",
  Active: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  Expired: "bg-amber-50 text-amber-800 ring-amber-200",
  Terminated: "bg-rose-50 text-rose-800 ring-rose-200",
  Archived: "bg-stone-100 text-stone-700 ring-stone-200",
};

type ContractStatusBadgeProps = {
  status: ContractStatus;
};

export function ContractStatusBadge({ status }: ContractStatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset ${statusStyles[status]}`}
    >
      {status}
    </span>
  );
}

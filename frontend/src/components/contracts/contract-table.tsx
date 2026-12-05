import type { ContractRead } from "@/lib/api/types";
import { ContractStatusBadge } from "./contract-status-badge";

type ContractTableProps = {
  contracts: ContractRead[];
};

function formatDate(value: string | null): string {
  if (!value) {
    return "—";
  }

  const date = new Date(`${value}T00:00:00`);
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date);
}

export function ContractTable({ contracts }: ContractTableProps) {
  return (
    <>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full border-separate border-spacing-0 text-left">
          <thead>
            <tr className="text-xs font-medium uppercase tracking-wide text-slate-500">
              <th scope="col" className="border-b border-slate-200 px-5 py-3">
                Contract
              </th>
              <th scope="col" className="border-b border-slate-200 px-4 py-3">
                Client
              </th>
              <th scope="col" className="border-b border-slate-200 px-4 py-3">
                Status
              </th>
              <th scope="col" className="border-b border-slate-200 px-4 py-3">
                Category
              </th>
              <th scope="col" className="border-b border-slate-200 px-4 py-3">
                Effective
              </th>
              <th scope="col" className="border-b border-slate-200 px-4 py-3">
                Expires
              </th>
            </tr>
          </thead>
          <tbody>
            {contracts.map((contract) => (
              <tr key={contract.id} className="group">
                <th
                  scope="row"
                  className="max-w-72 border-b border-slate-100 px-5 py-4 text-sm font-semibold text-slate-900"
                >
                  <span className="block truncate">{contract.title}</span>
                </th>
                <td className="border-b border-slate-100 px-4 py-4 text-sm text-slate-600">
                  {contract.client?.name ?? "—"}
                </td>
                <td className="border-b border-slate-100 px-4 py-4">
                  <ContractStatusBadge status={contract.status} />
                </td>
                <td className="border-b border-slate-100 px-4 py-4 text-sm text-slate-600">
                  {contract.category?.name ?? "—"}
                </td>
                <td className="whitespace-nowrap border-b border-slate-100 px-4 py-4 text-sm text-slate-600">
                  {formatDate(contract.effective_date)}
                </td>
                <td className="whitespace-nowrap border-b border-slate-100 px-4 py-4 text-sm text-slate-600">
                  {formatDate(contract.expiration_date)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid gap-3 p-3 md:hidden">
        {contracts.map((contract) => (
          <article
            key={contract.id}
            className="rounded-lg border border-slate-200 bg-white p-4"
          >
            <div className="flex items-start justify-between gap-3">
              <h3 className="text-sm font-semibold leading-5 text-slate-900">
                {contract.title}
              </h3>
              <ContractStatusBadge status={contract.status} />
            </div>
            <p className="mt-1 text-sm text-slate-600">
              {contract.client?.name ?? "No client"}
            </p>
            <dl className="mt-4 grid grid-cols-2 gap-x-3 gap-y-3 text-xs">
              <div>
                <dt className="text-slate-500">Category</dt>
                <dd className="mt-1 font-medium text-slate-800">
                  {contract.category?.name ?? "—"}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Effective</dt>
                <dd className="mt-1 font-medium text-slate-800">
                  {formatDate(contract.effective_date)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Expires</dt>
                <dd className="mt-1 font-medium text-slate-800">
                  {formatDate(contract.expiration_date)}
                </dd>
              </div>
            </dl>
          </article>
        ))}
      </div>
    </>
  );
}

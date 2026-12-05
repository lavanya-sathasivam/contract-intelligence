"use client";

import type { FormEvent } from "react";
import type {
  CategoryRead,
  ClientRead,
  ContractListParams,
  ContractStatus,
  TagRead,
} from "@/lib/api/types";

const statuses: ContractStatus[] = [
  "Draft",
  "Active",
  "Expired",
  "Terminated",
  "Archived",
];

type ContractFiltersProps = {
  clients: ClientRead[];
  categories: CategoryRead[];
  tags: TagRead[];
  filters: ContractListParams;
  optionsLoading: boolean;
  optionsError: string | null;
  onFiltersChange: (filters: ContractListParams) => void;
  onApply: (event: FormEvent<HTMLFormElement>) => void;
  onClear: () => void;
  onRetryOptions: () => void;
};

function uniqueById<T extends { id: number; name: string }>(items: T[]): T[] {
  return Array.from(new Map(items.map((item) => [item.id, item])).values()).sort(
    (left, right) => left.name.localeCompare(right.name),
  );
}

const inputClassName =
  "mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200";

export function ContractFilters({
  clients,
  categories,
  tags,
  filters,
  optionsLoading,
  optionsError,
  onFiltersChange,
  onApply,
  onClear,
  onRetryOptions,
}: ContractFiltersProps) {
  const uniqueClients = uniqueById(clients);
  const uniqueCategories = uniqueById(categories);
  const uniqueTags = uniqueById(tags);
  const optionsUnavailable = Boolean(optionsError);
  const optionsDisabled = optionsLoading || optionsUnavailable;

  function update<K extends keyof ContractListParams>(
    key: K,
    value: ContractListParams[K],
  ) {
    onFiltersChange({ ...filters, [key]: value });
  }

  function toggleTag(tagId: number) {
    const selected = filters.tag_ids ?? [];
    update(
      "tag_ids",
      selected.includes(tagId)
        ? selected.filter((selectedId) => selectedId !== tagId)
        : [...selected, tagId],
    );
  }

  return (
    <form
      onSubmit={onApply}
      className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5"
    >
      {optionsError && (
        <div
          role="alert"
          className="mb-4 flex flex-col gap-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900 sm:flex-row sm:items-center sm:justify-between"
        >
          <p>Filter options could not be loaded: {optionsError}</p>
          <button
            type="button"
            onClick={onRetryOptions}
            className="shrink-0 rounded-md border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-rose-100"
          >
            Retry options
          </button>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <label className="text-xs font-medium text-slate-600">
          Search contracts or clients
          <input
            className={inputClassName}
            type="search"
            placeholder="Search by title or client"
            value={filters.q ?? ""}
            onChange={(event) => update("q", event.target.value)}
          />
        </label>

        <label className="text-xs font-medium text-slate-600">
          Client
          <select
            className={inputClassName}
            disabled={optionsDisabled}
            value={filters.client_id ?? ""}
            onChange={(event) =>
              update(
                "client_id",
                event.target.value ? Number(event.target.value) : undefined,
              )
            }
          >
            <option value="">
              {optionsLoading
                ? "Loading clients…"
                : optionsUnavailable
                  ? "Client options unavailable"
                  : "All clients"}
            </option>
            {uniqueClients.map((client) => (
              <option key={client.id} value={client.id}>
                {client.name}
              </option>
            ))}
          </select>
        </label>

        <label className="text-xs font-medium text-slate-600">
          Status
          <select
            className={inputClassName}
            value={filters.status ?? ""}
            onChange={(event) =>
              update(
                "status",
                event.target.value
                  ? (event.target.value as ContractStatus)
                  : undefined,
              )
            }
          >
            <option value="">All statuses</option>
            {statuses.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
        </label>

        <label className="text-xs font-medium text-slate-600">
          Category
          <select
            className={inputClassName}
            disabled={optionsDisabled}
            value={filters.category_id ?? ""}
            onChange={(event) =>
              update(
                "category_id",
                event.target.value ? Number(event.target.value) : undefined,
              )
            }
          >
            <option value="">
              {optionsLoading
                ? "Loading categories…"
                : optionsUnavailable
                  ? "Category options unavailable"
                  : "All categories"}
            </option>
            {uniqueCategories.map((category) => (
              <option key={category.id} value={category.id}>
                {category.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      <fieldset className="mt-5">
        <legend className="text-xs font-medium text-slate-600">
          Effective date range
        </legend>
        <div className="mt-1 grid gap-3 sm:grid-cols-2">
          <label className="text-xs text-slate-500">
            From
            <input
              className={inputClassName}
              type="date"
              value={filters.effective_date_from ?? ""}
              onChange={(event) =>
                update("effective_date_from", event.target.value)
              }
            />
          </label>
          <label className="text-xs text-slate-500">
            To
            <input
              className={inputClassName}
              type="date"
              value={filters.effective_date_to ?? ""}
              onChange={(event) =>
                update("effective_date_to", event.target.value)
              }
            />
          </label>
        </div>
      </fieldset>

      <fieldset className="mt-4">
        <legend className="text-xs font-medium text-slate-600">
          Expiration date range
        </legend>
        <div className="mt-1 grid gap-3 sm:grid-cols-2">
          <label className="text-xs text-slate-500">
            From
            <input
              className={inputClassName}
              type="date"
              value={filters.expiration_date_from ?? ""}
              onChange={(event) =>
                update("expiration_date_from", event.target.value)
              }
            />
          </label>
          <label className="text-xs text-slate-500">
            To
            <input
              className={inputClassName}
              type="date"
              value={filters.expiration_date_to ?? ""}
              onChange={(event) =>
                update("expiration_date_to", event.target.value)
              }
            />
          </label>
        </div>
      </fieldset>

      <fieldset className="mt-5">
        <legend className="text-xs font-medium text-slate-600">Tags</legend>
        {optionsLoading ? (
          <p className="mt-2 text-xs text-slate-400">Loading tags…</p>
        ) : optionsUnavailable ? (
          <p className="mt-2 text-xs text-slate-400">
            Tag filters are unavailable until the options load.
          </p>
        ) : uniqueTags.length > 0 ? (
          <div className="mt-2 flex flex-wrap gap-2">
            {uniqueTags.map((tag) => {
              const selected = filters.tag_ids?.includes(tag.id) ?? false;
              return (
                <button
                  key={tag.id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => toggleTag(tag.id)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                    selected
                      ? "border-slate-800 bg-slate-800 text-white"
                      : "border-slate-200 bg-white text-slate-600 hover:border-slate-400"
                  }`}
                >
                  {tag.name}
                </button>
              );
            })}
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-400">
            Tags will appear when contracts have been assigned tags.
          </p>
        )}
      </fieldset>

      <div className="mt-5 flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-4">
        <button
          type="button"
          onClick={onClear}
          className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100"
        >
          Clear filters
        </button>
        <button
          type="submit"
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-slate-400 focus:ring-offset-2"
        >
          Apply filters
        </button>
      </div>
    </form>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import { getContracts } from "@/lib/api/contracts";
import {
  getCategories,
  getClients,
  getTags,
} from "@/lib/api/resources";
import type {
  CategoryRead,
  ClientRead,
  ContractListParams,
  ContractRead,
  TagRead,
} from "@/lib/api/types";
import { ContractFilters } from "./contract-filters";
import { ContractTable } from "./contract-table";

function normalizeFilters(filters: ContractListParams): ContractListParams {
  const normalized: ContractListParams = {};
  if (filters.q?.trim()) normalized.q = filters.q.trim();
  if (filters.client_id !== undefined) normalized.client_id = filters.client_id;
  if (filters.status) normalized.status = filters.status;
  if (filters.category_id !== undefined) {
    normalized.category_id = filters.category_id;
  }
  if (filters.effective_date_from) {
    normalized.effective_date_from = filters.effective_date_from;
  }
  if (filters.effective_date_to) {
    normalized.effective_date_to = filters.effective_date_to;
  }
  if (filters.expiration_date_from) {
    normalized.expiration_date_from = filters.expiration_date_from;
  }
  if (filters.expiration_date_to) {
    normalized.expiration_date_to = filters.expiration_date_to;
  }
  if (filters.tag_ids?.length) normalized.tag_ids = filters.tag_ids;
  return normalized;
}

function hasActiveFilters(filters: ContractListParams): boolean {
  return Object.keys(filters).length > 0;
}

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "The contracts could not be loaded. Please try again.";
}

export function ContractsDashboard() {
  const [contracts, setContracts] = useState<ContractRead[]>([]);
  const [clients, setClients] = useState<ClientRead[]>([]);
  const [categories, setCategories] = useState<CategoryRead[]>([]);
  const [tags, setTags] = useState<TagRead[]>([]);
  const [draftFilters, setDraftFilters] = useState<ContractListParams>({});
  const [appliedFilters, setAppliedFilters] = useState<ContractListParams>({});
  const [reloadKey, setReloadKey] = useState(0);
  const [filterOptionsReloadKey, setFilterOptionsReloadKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filterOptionsLoading, setFilterOptionsLoading] = useState(true);
  const [filterOptionsError, setFilterOptionsError] = useState<string | null>(
    null,
  );

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    Promise.all([
      getClients(controller.signal),
      getCategories(controller.signal),
      getTags(controller.signal),
    ])
      .then(([clientResults, categoryResults, tagResults]) => {
        if (!active) return;
        setClients(clientResults);
        setCategories(categoryResults);
        setTags(tagResults);
      })
      .catch((requestError: unknown) => {
        if (!active || controller.signal.aborted) return;
        setFilterOptionsError(getErrorMessage(requestError));
      })
      .finally(() => {
        if (active) setFilterOptionsLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [filterOptionsReloadKey]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getContracts(appliedFilters, controller.signal)
      .then((result) => {
        if (!active) return;
        setContracts(result);
      })
      .catch((requestError: unknown) => {
        if (!active || controller.signal.aborted) return;
        setError(getErrorMessage(requestError));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [appliedFilters, reloadKey]);

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    setAppliedFilters(normalizeFilters(draftFilters));
  }

  function clearFilters() {
    setLoading(true);
    setError(null);
    setDraftFilters({});
    setAppliedFilters({});
  }

  function retry() {
    setLoading(true);
    setError(null);
    setReloadKey((key) => key + 1);
  }

  return (
    <div>
      <div className="mb-7 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
            Contract management
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
            Contracts
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
            Search and review contract records across your workspace.
          </p>
        </div>
        <div className="flex items-center justify-between gap-4 sm:justify-end">
          <p className="text-sm text-slate-500" aria-live="polite">
            {loading
              ? "Loading contracts…"
              : `${contracts.length} ${contracts.length === 1 ? "contract" : "contracts"}`}
          </p>
          <Link
            href="/contracts/new"
            className="shrink-0 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-slate-400 focus:ring-offset-2"
          >
            New contract
          </Link>
        </div>
      </div>

      <ContractFilters
        clients={clients}
        categories={categories}
        tags={tags}
        filters={draftFilters}
        optionsLoading={filterOptionsLoading}
        optionsError={filterOptionsError}
        onFiltersChange={setDraftFilters}
        onApply={applyFilters}
        onClear={clearFilters}
        onRetryOptions={() => {
          setFilterOptionsLoading(true);
          setFilterOptionsError(null);
          setFilterOptionsReloadKey((key) => key + 1);
        }}
      />

      <section
        aria-label="Contract list"
        aria-busy={loading}
        className="mt-6 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
      >
        {error ? (
          <div
            role="alert"
            className="flex flex-col items-start gap-4 p-6 sm:flex-row sm:items-center sm:justify-between"
          >
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                Contracts could not be loaded
              </h2>
              <p className="mt-1 text-sm text-slate-600">{error}</p>
            </div>
            <button
              type="button"
              onClick={retry}
              className="rounded-lg border border-slate-300 px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Try again
            </button>
          </div>
        ) : loading ? (
          <div
            role="status"
            className="flex min-h-40 items-center justify-center gap-3 p-6 text-sm text-slate-600"
          >
            <span
              aria-hidden="true"
              className="size-4 animate-spin rounded-full border-2 border-slate-200 border-t-slate-700"
            />
            Loading contract records…
          </div>
        ) : contracts.length === 0 ? (
          <div className="px-6 py-14 text-center">
            <h2 className="text-base font-semibold text-slate-900">
              {hasActiveFilters(appliedFilters)
                ? "No contracts match these filters"
                : "No contracts yet"}
            </h2>
            <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-500">
              {hasActiveFilters(appliedFilters)
                ? "Try changing or clearing the filters to see more results."
                : "Contract records will appear here when they are available."}
            </p>
            {hasActiveFilters(appliedFilters) && (
              <button
                type="button"
                onClick={clearFilters}
                className="mt-4 text-sm font-semibold text-slate-800 underline underline-offset-4"
              >
                Clear filters
              </button>
            )}
          </div>
        ) : (
          <ContractTable contracts={contracts} />
        )}
      </section>
    </div>
  );
}

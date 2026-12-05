"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import { createClient, getClients } from "@/lib/api/resources";
import type { ClientRead } from "@/lib/api/types";

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The client request could not be completed.";
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium" }).format(date);
}

export function ClientListPage() {
  const [clients, setClients] = useState<ClientRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [query, setQuery] = useState("");
  const [name, setName] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [createSuccess, setCreateSuccess] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const createInProgressRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getClients(controller.signal)
      .then((results) => {
        if (active) setClients(results);
      })
      .catch((error: unknown) => {
        if (active && !controller.signal.aborted) {
          setLoadError(messageFrom(error));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadKey]);

  async function submitClient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createInProgressRef.current) return;

    const cleanName = name.trim();
    if (!cleanName) {
      setValidationError("Enter a client name.");
      return;
    }
    if (cleanName.length > 255) {
      setValidationError("Client names must be 255 characters or fewer.");
      return;
    }

    createInProgressRef.current = true;
    setCreating(true);
    setValidationError(null);
    setCreateError(null);
    setCreateSuccess(null);
    try {
      const created = await createClient({ name: cleanName });
      setClients((current) =>
        [...current, created].sort((first, second) =>
          first.name.localeCompare(second.name),
        ),
      );
      setName("");
      setCreateSuccess(`${created.name} was created.`);
    } catch (error: unknown) {
      setCreateError(messageFrom(error));
    } finally {
      createInProgressRef.current = false;
      setCreating(false);
    }
  }

  const normalizedQuery = query.trim().toLocaleLowerCase();
  const filteredClients = clients.filter((client) =>
    client.name.toLocaleLowerCase().includes(normalizedQuery),
  );

  return (
    <div className="mx-auto max-w-5xl">
      <header className="mb-7">
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
          Contract management
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
          Clients
        </h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Maintain the client records used by your contracts.
        </p>
      </header>

      <section
        aria-labelledby="create-client-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <h2
          id="create-client-heading"
          className="text-base font-semibold text-slate-950"
        >
          Add a client
        </h2>
        <form
          noValidate
          onSubmit={submitClient}
          className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end"
        >
          <label className="block flex-1">
            <span className="text-sm font-medium text-slate-800">
              Client name *
            </span>
            <input
              required
              maxLength={255}
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setValidationError(null);
                setCreateError(null);
                setCreateSuccess(null);
              }}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
            />
          </label>
          <button
            type="submit"
            disabled={creating}
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {creating ? "Creating…" : "Create client"}
          </button>
        </form>
        {validationError && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            {validationError}
          </p>
        )}
        {createError && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            Client could not be created: {createError}
          </p>
        )}
        {createSuccess && (
          <p role="status" className="mt-3 text-sm text-emerald-800">
            {createSuccess}
          </p>
        )}
      </section>

      <section
        aria-labelledby="client-list-heading"
        aria-busy={loading}
        className="mt-6 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
      >
        <div className="flex flex-col gap-3 border-b border-slate-100 p-5 sm:flex-row sm:items-end sm:justify-between sm:p-6">
          <div>
            <h2
              id="client-list-heading"
              className="text-base font-semibold text-slate-950"
            >
              Client directory
            </h2>
            <p className="mt-1 text-sm text-slate-500" aria-live="polite">
              {loading
                ? "Loading clients…"
                : `${filteredClients.length} ${filteredClients.length === 1 ? "client" : "clients"}`}
            </p>
          </div>
          <label className="block w-full sm:max-w-xs">
            <span className="sr-only">Search clients</span>
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search clients"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
            />
          </label>
        </div>

        {loadError ? (
          <div
            role="alert"
            className="flex flex-col items-start gap-3 p-6 sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-sm text-rose-700">
              Clients could not be loaded: {loadError}
            </p>
            <button
              type="button"
              onClick={() => {
                setLoading(true);
                setLoadError(null);
                setReloadKey((key) => key + 1);
              }}
              className="rounded-lg border border-slate-300 px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Try again
            </button>
          </div>
        ) : loading ? (
          <div
            role="status"
            className="flex min-h-36 items-center justify-center p-6 text-sm text-slate-600"
          >
            Loading clients…
          </div>
        ) : filteredClients.length === 0 ? (
          <div className="px-6 py-12 text-center">
            <h3 className="text-sm font-semibold text-slate-900">
              {normalizedQuery
                ? "No clients match your search"
                : "No clients yet"}
            </h3>
            <p className="mt-2 text-sm text-slate-500">
              {normalizedQuery
                ? "Try a different client name."
                : "Create a client to make it available for contract records."}
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {filteredClients.map((client) => (
              <li
                key={client.id}
                className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-slate-900">
                    {client.name}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Added {formatDate(client.created_at)}
                  </p>
                </div>
                <Link
                  href={`/clients/${client.id}`}
                  className="shrink-0 text-sm font-semibold text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-950"
                >
                  View client
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

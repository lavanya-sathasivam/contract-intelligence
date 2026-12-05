"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import { getClient, updateClient } from "@/lib/api/resources";
import type { ClientRead } from "@/lib/api/types";

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The client request could not be completed.";
}

function formatDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

type ClientDetailsPageProps = {
  clientId: number;
};

export function ClientDetailsPage({ clientId }: ClientDetailsPageProps) {
  const validId = Number.isSafeInteger(clientId) && clientId > 0;
  const [client, setClient] = useState<ClientRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const saveInProgressRef = useRef(false);

  useEffect(() => {
    if (!validId) return;
    const controller = new AbortController();
    let active = true;

    getClient(clientId, controller.signal)
      .then((result) => {
        if (active) setClient(result);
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
  }, [clientId, reloadKey, validId]);

  function startEditing() {
    if (!client) return;
    setName(client.name);
    setValidationError(null);
    setSaveError(null);
    setSaveSuccess(null);
    setEditing(true);
  }

  async function saveClient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!client || saveInProgressRef.current) return;

    const cleanName = name.trim();
    if (!cleanName) {
      setValidationError("Enter a client name.");
      return;
    }
    if (cleanName.length > 255) {
      setValidationError("Client names must be 255 characters or fewer.");
      return;
    }

    saveInProgressRef.current = true;
    setSaving(true);
    setValidationError(null);
    setSaveError(null);
    setSaveSuccess(null);
    try {
      const updated = await updateClient(clientId, { name: cleanName });
      setClient(updated);
      setName(updated.name);
      setEditing(false);
      setSaveSuccess("Client details updated successfully.");
    } catch (error: unknown) {
      setSaveError(messageFrom(error));
    } finally {
      saveInProgressRef.current = false;
      setSaving(false);
    }
  }

  if (!validId || loadError) {
    return (
      <section
        role="alert"
        className="mx-auto max-w-3xl rounded-xl border border-rose-200 bg-white p-6 shadow-sm"
      >
        <h1 className="text-xl font-semibold text-slate-950">
          Client details unavailable
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          {validId ? loadError : "The client ID is invalid."}
        </p>
        <div className="mt-5 flex flex-wrap gap-4">
          {validId && (
            <button
              type="button"
              onClick={() => {
                setLoading(true);
                setLoadError(null);
                setReloadKey((key) => key + 1);
              }}
              className="text-sm font-semibold text-slate-800 underline underline-offset-4"
            >
              Try again
            </button>
          )}
          <Link
            href="/clients"
            className="text-sm font-semibold text-slate-800 underline underline-offset-4"
          >
            Return to clients
          </Link>
        </div>
      </section>
    );
  }

  if (loading || !client) {
    return (
      <div role="status" className="py-16 text-center text-sm text-slate-600">
        Loading client details…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl">
      <Link
        href="/clients"
        className="text-sm font-medium text-slate-600 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
      >
        Back to clients
      </Link>
      <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Client details
            </p>
            <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight text-slate-950">
              {client.name}
            </h1>
          </div>
          {!editing && (
            <button
              type="button"
              onClick={startEditing}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Edit client
            </button>
          )}
        </div>

        {saveSuccess && (
          <p
            role="status"
            className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
          >
            {saveSuccess}
          </p>
        )}

        {editing ? (
          <form
            noValidate
            onSubmit={saveClient}
            className="mt-7 border-t border-slate-100 pt-6"
          >
            <label className="block">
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
                  setSaveError(null);
                }}
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
              />
            </label>
            {validationError && (
              <p role="alert" className="mt-3 text-sm text-rose-700">
                {validationError}
              </p>
            )}
            {saveError && (
              <p role="alert" className="mt-3 text-sm text-rose-700">
                Client could not be updated: {saveError}
              </p>
            )}
            <div className="mt-5 flex flex-wrap gap-3">
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {saving ? "Saving…" : "Save changes"}
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => {
                  setEditing(false);
                  setValidationError(null);
                  setSaveError(null);
                }}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Cancel
              </button>
            </div>
          </form>
        ) : (
          <dl className="mt-7 grid gap-x-8 gap-y-6 border-t border-slate-100 pt-6 sm:grid-cols-2">
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Client ID
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">{client.id}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Created
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {formatDateTime(client.created_at)}
              </dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Last updated
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {formatDateTime(client.updated_at)}
              </dd>
            </div>
          </dl>
        )}
      </section>
    </div>
  );
}

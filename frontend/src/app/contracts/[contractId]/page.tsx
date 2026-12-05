"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import {
  type FormEvent,
  Suspense,
  useEffect,
  useRef,
  useState,
} from "react";
import { ApiError } from "@/lib/api/client";
import { getContract, updateContract } from "@/lib/api/contracts";
import { getCategories, getClients } from "@/lib/api/resources";
import type {
  CategoryRead,
  ClientRead,
  ContractRead,
  ContractStatus,
  ContractUpdateInput,
} from "@/lib/api/types";
import { ContractStatusBadge } from "@/components/contracts/contract-status-badge";
import { ContractVersionsPanel } from "@/components/contracts/contract-versions-panel";

const contractStatuses: ContractStatus[] = [
  "Draft",
  "Active",
  "Expired",
  "Terminated",
  "Archived",
];

interface ContractEditValues {
  title: string;
  clientId: string;
  effectiveDate: string;
  expirationDate: string;
  status: ContractStatus | "";
  categoryId: string;
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${value}T00:00:00Z`));
}

function isValidDateInput(value: string): boolean {
  if (!value) return true;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (year < 1 || month < 1 || month > 12 || day < 1) return false;

  const leapYear =
    year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const daysInMonth = [
    31,
    leapYear ? 29 : 28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
  ];
  return day <= daysInMonth[month - 1];
}

function messageFrom(
  error: unknown,
  fallback = "The contract could not be loaded.",
): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return fallback;
}

function ContractDetailsContent() {
  const { contractId: rawContractId } = useParams<{ contractId: string }>();
  const contractId = Number(rawContractId);
  const validId = Number.isSafeInteger(contractId) && contractId > 0;
  const [contract, setContract] = useState<ContractRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loadedContractId, setLoadedContractId] = useState<number | null>(null);
  const [errorContractId, setErrorContractId] = useState<number | null>(null);
  const [clients, setClients] = useState<ClientRead[]>([]);
  const [categories, setCategories] = useState<CategoryRead[]>([]);
  const [clientsLoading, setClientsLoading] = useState(true);
  const [categoriesLoading, setCategoriesLoading] = useState(true);
  const [clientsError, setClientsError] = useState<string | null>(null);
  const [categoriesError, setCategoriesError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [editValues, setEditValues] = useState<ContractEditValues>({
    title: "",
    clientId: "",
    effectiveDate: "",
    expirationDate: "",
    status: "",
    categoryId: "",
  });
  const [validationError, setValidationError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [refreshWarning, setRefreshWarning] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const submissionInProgressRef = useRef(false);

  useEffect(() => {
    if (!validId) return;

    const controller = new AbortController();
    let active = true;
    getContract(contractId, controller.signal)
      .then((result) => {
        if (active) {
          setContract(result);
          setLoadedContractId(contractId);
          setError(null);
          setErrorContractId(null);
        }
      })
      .catch((requestError: unknown) => {
        if (active && !controller.signal.aborted) {
          setError(messageFrom(requestError));
          setErrorContractId(contractId);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, validId]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getClients(controller.signal)
      .then((results) => {
        if (active) setClients(results);
      })
      .catch((requestError: unknown) => {
        if (active && !controller.signal.aborted) {
          setClientsError(messageFrom(requestError));
        }
      })
      .finally(() => {
        if (active) setClientsLoading(false);
      });

    getCategories(controller.signal)
      .then((results) => {
        if (active) setCategories(results);
      })
      .catch((requestError: unknown) => {
        if (active && !controller.signal.aborted) {
          setCategoriesError(messageFrom(requestError));
        }
      })
      .finally(() => {
        if (active) setCategoriesLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  function startEditing() {
    if (!contract) return;
    setEditValues({
      title: contract.title,
      clientId: contract.client_id === null ? "" : String(contract.client_id),
      effectiveDate: contract.effective_date ?? "",
      expirationDate: contract.expiration_date ?? "",
      status: contract.status,
      categoryId:
        contract.category_id === null ? "" : String(contract.category_id),
    });
    setValidationError(null);
    setSaveError(null);
    setSaveSuccess(null);
    setRefreshWarning(null);
    setEditing(true);
  }

  function updateEditValue<K extends keyof ContractEditValues>(
    key: K,
    value: ContractEditValues[K],
  ) {
    setEditValues((current) => ({ ...current, [key]: value }));
    setValidationError(null);
    setSaveError(null);
    setSaveSuccess(null);
  }

  function cancelEditing() {
    setEditing(false);
    setValidationError(null);
    setSaveError(null);
    setRefreshWarning(null);
  }

  async function saveChanges(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!contract || submissionInProgressRef.current) return;

    const errors: string[] = [];
    const title = editValues.title.trim();
    if (!title) errors.push("Enter a contract title.");
    if (!editValues.status) errors.push("Select a contract status.");
    if (!isValidDateInput(editValues.effectiveDate)) {
      errors.push("Enter a valid effective date.");
    }
    if (!isValidDateInput(editValues.expirationDate)) {
      errors.push("Enter a valid expiration date.");
    }
    if (
      editValues.effectiveDate &&
      editValues.expirationDate &&
      editValues.effectiveDate > editValues.expirationDate
    ) {
      errors.push("Expiration date must be on or after the effective date.");
    }

    const clientId =
      editValues.clientId === "" ? null : Number(editValues.clientId);
    const categoryId =
      editValues.categoryId === "" ? null : Number(editValues.categoryId);
    if (
      clientId !== null &&
      (!Number.isSafeInteger(clientId) || clientId < 1)
    ) {
      errors.push("Select a valid client.");
    }
    if (
      categoryId !== null &&
      (!Number.isSafeInteger(categoryId) || categoryId < 1)
    ) {
      errors.push("Select a valid category.");
    }

    if (errors.length > 0) {
      setValidationError(errors.join(" "));
      setSaveError(null);
      setSaveSuccess(null);
      return;
    }

    const status = editValues.status;
    if (!status) return;

    const payload: ContractUpdateInput = {
      title,
      client_id: clientId,
      effective_date: editValues.effectiveDate || null,
      expiration_date: editValues.expirationDate || null,
      status,
      category_id: categoryId,
    };

    submissionInProgressRef.current = true;
    setSaving(true);
    setValidationError(null);
    setSaveError(null);
    setSaveSuccess(null);
    setRefreshWarning(null);

    try {
      const updated = await updateContract(contractId, payload);
      setContract(updated);
      setEditing(false);
      setSaveSuccess("Contract details updated successfully.");

      try {
        setContract(await getContract(contractId));
      } catch (requestError: unknown) {
        setRefreshWarning(
          `Changes were saved, but the latest details could not be refreshed: ${messageFrom(requestError)}`,
        );
      }
    } catch (requestError: unknown) {
      setSaveError(
        messageFrom(requestError, "Contract details could not be updated."),
      );
    } finally {
      submissionInProgressRef.current = false;
      setSaving(false);
    }
  }

  const currentError = errorContractId === contractId ? error : null;
  const contractLoading = loading || loadedContractId !== contractId;

  if (!validId || currentError) {
    return (
      <section
        role="alert"
        className="mx-auto max-w-3xl rounded-xl border border-rose-200 bg-white p-6 shadow-sm"
      >
        <h1 className="text-xl font-semibold text-slate-950">
          Contract details unavailable
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          {validId ? currentError : "The contract ID is invalid."}
        </p>
        <Link
          href="/"
          className="mt-5 inline-block text-sm font-semibold text-slate-800 underline underline-offset-4"
        >
          Return to contracts
        </Link>
      </section>
    );
  }

  if (contractLoading || !contract) {
    return (
      <div role="status" className="py-16 text-center text-sm text-slate-600">
        Loading contract details…
      </div>
    );
  }

  const clientOptions =
    contract.client &&
    !clients.some((client) => client.id === contract.client_id)
      ? [contract.client, ...clients]
      : clients;
  const categoryOptions =
    contract.category &&
    !categories.some((category) => category.id === contract.category_id)
      ? [contract.category, ...categories]
      : categories;

  return (
    <div className="mx-auto max-w-4xl">
      <Link
        href="/"
        className="text-sm font-medium text-slate-600 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
      >
        Back to contracts
      </Link>
      <section className="mt-5 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
              Contract details
            </p>
            <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight text-slate-950">
              {contract.title}
            </h1>
          </div>
          <div className="flex items-center gap-3">
            <ContractStatusBadge status={contract.status} />
            {!editing && (
              <button
                type="button"
                onClick={startEditing}
                className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                Edit metadata
              </button>
            )}
          </div>
        </div>

        {saveSuccess && (
          <p
            role="status"
            className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
          >
            {saveSuccess}
          </p>
        )}
        {refreshWarning && (
          <p
            role="status"
            className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
          >
            {refreshWarning}
          </p>
        )}

        {editing ? (
          <form
            noValidate
            onSubmit={saveChanges}
            className="mt-7 border-t border-slate-100 pt-6"
          >
            <div className="grid gap-5 sm:grid-cols-2">
              <label className="block sm:col-span-2">
                <span className="text-sm font-medium text-slate-800">
                  Contract title *
                </span>
                <input
                  required
                  maxLength={500}
                  value={editValues.title}
                  onChange={(event) =>
                    updateEditValue("title", event.target.value)
                  }
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                />
              </label>

              <label className="block">
                <span className="text-sm font-medium text-slate-800">
                  Client
                </span>
                <select
                  value={editValues.clientId}
                  disabled={clientsLoading}
                  onChange={(event) =>
                    updateEditValue("clientId", event.target.value)
                  }
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100"
                >
                  <option value="">No client selected</option>
                  {clientOptions.map((client) => (
                    <option key={client.id} value={client.id}>
                      {client.name}
                    </option>
                  ))}
                </select>
                {clientsError && (
                  <span role="alert" className="mt-1 block text-xs text-rose-700">
                    Client options could not be loaded: {clientsError}
                  </span>
                )}
              </label>

              <label className="block">
                <span className="text-sm font-medium text-slate-800">
                  Status *
                </span>
                <select
                  required
                  value={editValues.status}
                  onChange={(event) => {
                    const selectedStatus =
                      contractStatuses.find(
                        (status) => status === event.target.value,
                      ) ?? "";
                    updateEditValue("status", selectedStatus);
                  }}
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                >
                  <option value="">Select a status</option>
                  {contractStatuses.map((status) => (
                    <option key={status} value={status}>
                      {status}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="text-sm font-medium text-slate-800">
                  Effective date
                </span>
                <input
                  type="date"
                  value={editValues.effectiveDate}
                  onChange={(event) =>
                    updateEditValue("effectiveDate", event.target.value)
                  }
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                />
              </label>

              <label className="block">
                <span className="text-sm font-medium text-slate-800">
                  Expiration date
                </span>
                <input
                  type="date"
                  value={editValues.expirationDate}
                  onChange={(event) =>
                    updateEditValue("expirationDate", event.target.value)
                  }
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                />
              </label>

              <label className="block">
                <span className="text-sm font-medium text-slate-800">
                  Category
                </span>
                <select
                  value={editValues.categoryId}
                  disabled={categoriesLoading}
                  onChange={(event) =>
                    updateEditValue("categoryId", event.target.value)
                  }
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100"
                >
                  <option value="">No category selected</option>
                  {categoryOptions.map((category) => (
                    <option key={category.id} value={category.id}>
                      {category.name}
                    </option>
                  ))}
                </select>
                {categoriesError && (
                  <span role="alert" className="mt-1 block text-xs text-rose-700">
                    Category options could not be loaded: {categoriesError}
                  </span>
                )}
              </label>
            </div>

            <div className="mt-6 grid gap-5 border-t border-slate-100 pt-5 sm:grid-cols-2">
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                  Tags
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {contract.tags.length > 0
                    ? contract.tags.map((tag) => (
                        <span
                          key={tag.id}
                          className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700"
                        >
                          {tag.name}
                        </span>
                      ))
                    : "—"}
                </div>
              </div>
              <div>
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                  Document versions
                </p>
                <p className="mt-1.5 text-sm text-slate-900">
                  {contract.version_count}
                </p>
              </div>
            </div>

            {validationError && (
              <p
                role="alert"
                className="mt-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
              >
                {validationError}
              </p>
            )}
            {saveError && (
              <p
                role="alert"
                className="mt-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
              >
                {saveError}
              </p>
            )}

            <div className="mt-6 flex flex-wrap gap-3">
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {saving ? "Saving changes…" : "Save changes"}
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={cancelEditing}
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
                Client
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {contract.client?.name ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Category
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {contract.category?.name ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Effective date
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {formatDate(contract.effective_date)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Expiration date
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {formatDate(contract.expiration_date)}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Document versions
              </dt>
              <dd className="mt-1.5 text-sm text-slate-900">
                {contract.version_count}
              </dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Tags
              </dt>
              <dd className="mt-2 flex flex-wrap gap-2">
                {contract.tags.length > 0
                  ? contract.tags.map((tag) => (
                      <span
                        key={tag.id}
                        className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700"
                      >
                        {tag.name}
                      </span>
                    ))
                  : "—"}
              </dd>
            </div>
          </dl>
        )}
      </section>
      <ContractVersionsPanel
        contractId={contractId}
        onVersionCountChange={(versionCount) =>
          setContract((current) =>
            current ? { ...current, version_count: versionCount } : current,
          )
        }
      />
    </div>
  );
}

export default function ContractDetailsPage() {
  return (
    <Suspense
      fallback={
        <div role="status" className="py-16 text-center text-sm text-slate-600">
          Loading contract details…
        </div>
      }
    >
      <ContractDetailsContent />
    </Suspense>
  );
}

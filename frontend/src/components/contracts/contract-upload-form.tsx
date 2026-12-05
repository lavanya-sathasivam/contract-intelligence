"use client";

import Link from "next/link";
import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import { ApiError } from "@/lib/api/client";
import { createContract } from "@/lib/api/contracts";
import { suggestContractMetadata } from "@/lib/api/metadata";
import { getCategories, getClients, getTags } from "@/lib/api/resources";
import type {
  CategoryRead,
  ClientRead,
  ContractCreateInput,
  ContractMetadataSuggestions,
  ContractRead,
  ContractStatus,
  SuggestionStatus,
  TagRead,
} from "@/lib/api/types";

type AnalysisState = "idle" | "loading" | "ready" | "error";

type MetadataValues = {
  title: string;
  clientId: string;
  effectiveDate: string;
  expirationDate: string;
  status: ContractStatus | "";
  categoryId: string;
  tagIds: number[];
};

const initialMetadata: MetadataValues = {
  title: "",
  clientId: "",
  effectiveDate: "",
  expirationDate: "",
  status: "",
  categoryId: "",
  tagIds: [],
};

const statuses: ContractStatus[] = [
  "Draft",
  "Active",
  "Expired",
  "Terminated",
  "Archived",
];

const inputClassName =
  "mt-1.5 h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-50 disabled:text-slate-500";

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "The request could not be completed. Please try again.";
}

function validateFile(file: File): string | null {
  if (!file.name.trim()) {
    return "Choose a file with a valid filename.";
  }
  if (file.size === 0) {
    return "This file is empty. Choose a non-empty PDF or DOCX document.";
  }
  const extension = file.name.toLowerCase().split(".").pop();
  if (extension !== "pdf" && extension !== "docx") {
    return "Choose a PDF or DOCX file.";
  }
  return null;
}

function formatFileSize(size: number): string {
  if (size < 1024) return `${size} bytes`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function statusStyles(status: SuggestionStatus): string {
  switch (status) {
    case "suggested":
      return "bg-blue-50 text-blue-800 ring-blue-200";
    case "ambiguous":
      return "bg-amber-50 text-amber-800 ring-amber-200";
    case "unavailable":
      return "bg-slate-100 text-slate-700 ring-slate-200";
  }
}

function SuggestionStatusBadge({ status }: { status: SuggestionStatus }) {
  return (
    <span
      className={`inline-flex rounded-full px-2.5 py-1 text-[11px] font-semibold capitalize ring-1 ring-inset ${statusStyles(status)}`}
    >
      {status}
    </span>
  );
}

function SuggestionCard({
  label,
  value,
  status,
  reason,
  children,
}: {
  label: string;
  value: string | null;
  status: SuggestionStatus;
  reason: string | null;
  children?: ReactNode;
}) {
  return (
    <article className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{label}</h3>
        <SuggestionStatusBadge status={status} />
      </div>
      {children ?? (
        <p className="mt-2 text-sm text-slate-700">
          {value || "No value suggested"}
        </p>
      )}
      {reason && <p className="mt-2 text-xs leading-5 text-slate-500">{reason}</p>}
    </article>
  );
}

function valueForStatus(
  status: SuggestionStatus,
  value: string | null,
): string {
  return status === "suggested" ? value ?? "" : "";
}

function fieldOrigin(
  suggestion: { status: SuggestionStatus; value: string | null } | undefined,
  currentValue: string,
): string {
  if (!suggestion) return "Manual entry";
  if (suggestion.status !== "suggested") return "Manual entry";
  return currentValue === (suggestion.value ?? "") ? "Suggested" : "Edited";
}

export function ContractUploadForm() {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const submissionInProgressRef = useRef(false);
  const [file, setFile] = useState<File | null>(null);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [analysisState, setAnalysisState] = useState<AnalysisState>("idle");
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [suggestions, setSuggestions] =
    useState<ContractMetadataSuggestions | null>(null);
  const [manualEntry, setManualEntry] = useState(false);
  const [clientSuggestionName, setClientSuggestionName] = useState("");
  const [metadata, setMetadata] = useState<MetadataValues>(initialMetadata);
  const [clients, setClients] = useState<ClientRead[]>([]);
  const [categories, setCategories] = useState<CategoryRead[]>([]);
  const [tags, setTags] = useState<TagRead[]>([]);
  const [lookupsLoading, setLookupsLoading] = useState(true);
  const [lookupsError, setLookupsError] = useState<string | null>(null);
  const [lookupReloadKey, setLookupReloadKey] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [createdContract, setCreatedContract] = useState<ContractRead | null>(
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
      .catch((error: unknown) => {
        if (!active || controller.signal.aborted) return;
        setLookupsError(getErrorMessage(error));
      })
      .finally(() => {
        if (active) setLookupsLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [lookupReloadKey]);

  function resetDocumentReview() {
    setAnalysisState("idle");
    setAnalysisError(null);
    setSuggestions(null);
    setManualEntry(false);
    setClientSuggestionName("");
    setMetadata(initialMetadata);
    setSubmitError(null);
    setCreatedContract(null);
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0] ?? null;
    event.target.value = "";
    setSelectionError(null);
    resetDocumentReview();

    if (!selected) {
      setFile(null);
      return;
    }

    const validationError = validateFile(selected);
    if (validationError) {
      setFile(null);
      setSelectionError(validationError);
      return;
    }

    setFile(selected);
  }

  async function analyzeDocument() {
    if (!file || analysisState === "loading" || submitting) return;

    setAnalysisState("loading");
    setAnalysisError(null);
    setSuggestions(null);
    setManualEntry(false);
    setMetadata(initialMetadata);
    setClientSuggestionName("");
    try {
      const response = await suggestContractMetadata(file);
      const result = response.suggestions;
      setSuggestions(result);
      setClientSuggestionName(valueForStatus(result.client.status, result.client.value));
      setMetadata({
        ...initialMetadata,
        title: valueForStatus(result.title.status, result.title.value),
        effectiveDate: valueForStatus(
          result.effective_date.status,
          result.effective_date.value,
        ),
        expirationDate: valueForStatus(
          result.expiration_date.status,
          result.expiration_date.value,
        ),
      });
      setAnalysisState("ready");
    } catch (error) {
      setAnalysisError(getErrorMessage(error));
      setAnalysisState("error");
    }
  }

  function updateMetadata<K extends keyof MetadataValues>(
    key: K,
    value: MetadataValues[K],
  ) {
    setMetadata((current) => ({ ...current, [key]: value }));
  }

  function toggleTag(tagId: number) {
    setMetadata((current) => ({
      ...current,
      tagIds: current.tagIds.includes(tagId)
        ? current.tagIds.filter((selectedId) => selectedId !== tagId)
        : [...current.tagIds, tagId],
    }));
  }

  function retryLookups() {
    setLookupsLoading(true);
    setLookupsError(null);
    setLookupReloadKey((key) => key + 1);
  }

  async function submitContract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submissionInProgressRef.current) return;
    setSubmitError(null);

    if (!file) {
      setSelectionError("Select a PDF or DOCX document before creating a contract.");
      return;
    }

    const title = metadata.title.trim();
    if (!title) {
      setSubmitError("Enter a contract title.");
      return;
    }
    if (!metadata.status) {
      setSubmitError("Select a contract status.");
      return;
    }

    const payload: ContractCreateInput = {
      title,
      status: metadata.status,
      ...(metadata.clientId ? { client_id: Number(metadata.clientId) } : {}),
      ...(metadata.effectiveDate
        ? { effective_date: metadata.effectiveDate }
        : {}),
      ...(metadata.expirationDate
        ? { expiration_date: metadata.expirationDate }
        : {}),
      ...(metadata.categoryId
        ? { category_id: Number(metadata.categoryId) }
        : {}),
      ...(metadata.tagIds.length ? { tag_ids: metadata.tagIds } : {}),
    };

    submissionInProgressRef.current = true;
    setSubmitting(true);
    try {
      const result = await createContract(file, payload);
      setCreatedContract(result);
    } catch (error) {
      setSubmitError(getErrorMessage(error));
    } finally {
      submissionInProgressRef.current = false;
      setSubmitting(false);
    }
  }

  if (createdContract) {
    return (
      <section
        role="status"
        className="mx-auto max-w-2xl rounded-xl border border-emerald-200 bg-white p-6 shadow-sm sm:p-8"
      >
        <div className="flex size-11 items-center justify-center rounded-full bg-emerald-50 text-lg font-semibold text-emerald-800">
          ✓
        </div>
        <h1 className="mt-5 text-2xl font-semibold tracking-tight text-slate-950">
          Contract created
        </h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          {createdContract.title} was created successfully.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link
            href={`/contracts/${createdContract.id}`}
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700"
          >
            View contract details
          </Link>
          <Link
            href="/"
            className="rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Return to contracts
          </Link>
        </div>
      </section>
    );
  }

  const canEditMetadata = analysisState === "ready" || manualEntry;

  return (
    <div className="mx-auto max-w-5xl">
      <div className="mb-7 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
            Contract management
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
            New contract
          </h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">
            Select a document, review any available suggestions, then confirm
            the contract details.
          </p>
        </div>
        <Link
          href="/"
          className="text-sm font-medium text-slate-600 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
        >
          Back to contracts
        </Link>
      </div>

      <section
        aria-labelledby="document-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <div className="flex items-start gap-3">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700">
            1
          </span>
          <div className="min-w-0 flex-1">
            <h2
              id="document-heading"
              className="text-base font-semibold text-slate-950"
            >
              Choose a document
            </h2>
            <p className="mt-1 text-sm leading-6 text-slate-600">
              PDF and DOCX files are supported. Selecting a file does not
              upload it.
            </p>

            <input
              ref={fileInputRef}
              id="contract-document"
              type="file"
              accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              onChange={handleFileChange}
              className="sr-only"
            />

            {file ? (
              <div className="mt-4 flex flex-col gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-slate-900">
                    {file.name}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {file.name.toLowerCase().endsWith(".pdf") ? "PDF" : "DOCX"}
                    {" · "}
                    {formatFileSize(file.size)}
                  </p>
                </div>
                <div className="flex shrink-0 flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={submitting || analysisState === "loading"}
                    onClick={() => fileInputRef.current?.click()}
                    className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Replace document
                  </button>
                  <button
                    type="button"
                    disabled={submitting || analysisState === "loading"}
                    onClick={() => {
                      setFile(null);
                      setSelectionError(null);
                      resetDocumentReview();
                    }}
                    className="rounded-lg px-3.5 py-2 text-sm font-medium text-slate-600 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="mt-4 flex min-h-32 w-full flex-col items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center transition hover:border-slate-400 hover:bg-slate-100"
              >
                <span className="text-sm font-semibold text-slate-800">
                  Select a PDF or DOCX file
                </span>
                <span className="mt-1 text-xs text-slate-500">
                  File contents are checked when you analyze or create the
                  contract.
                </span>
              </button>
            )}

            {selectionError && (
              <p role="alert" className="mt-3 text-sm text-rose-700">
                {selectionError}
              </p>
            )}

            {file && (
              <div className="mt-4 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={analyzeDocument}
                  disabled={analysisState === "loading" || submitting}
                  className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-slate-400 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {analysisState === "loading"
                    ? "Analyzing document…"
                    : suggestions
                      ? "Analyze again"
                      : "Analyze document"}
                </button>
                <span aria-live="polite" className="text-xs text-slate-500">
                  {analysisState === "loading"
                    ? "Reading the document for identifiable metadata."
                    : analysisState === "ready"
                      ? "Suggestions are ready for your review."
                      : ""}
                </span>
              </div>
            )}

            {analysisError && (
              <div
                role="alert"
                className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-4"
              >
                <p className="text-sm font-medium text-rose-900">
                  Document analysis failed
                </p>
                <p className="mt-1 text-sm text-rose-800">{analysisError}</p>
                <button
                  type="button"
                  onClick={() => setManualEntry(true)}
                  className="mt-3 text-sm font-semibold text-rose-900 underline underline-offset-4"
                >
                  Continue with manual metadata
                </button>
              </div>
            )}
          </div>
        </div>
      </section>

      {canEditMetadata && (
        <>
          {suggestions && (
            <section
              aria-labelledby="suggestions-heading"
              className="mt-5 rounded-xl border border-blue-200 bg-blue-50/60 p-5 sm:p-6"
            >
              <div className="flex items-start gap-3">
                <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-blue-100 text-xs font-semibold text-blue-800">
                  2
                </span>
                <div className="min-w-0 flex-1">
                  <h2
                    id="suggestions-heading"
                    className="text-base font-semibold text-slate-950"
                  >
                    Document suggestions
                  </h2>
                  <p className="mt-1 text-sm leading-6 text-slate-600">
                    These values are temporary. Review or edit them before
                    explicitly creating the contract.
                  </p>

                  <div className="mt-4 grid gap-3 sm:grid-cols-2">
                    <SuggestionCard
                      label="Title"
                      value={suggestions.title.value}
                      status={suggestions.title.status}
                      reason={suggestions.title.reason}
                    />
                    <SuggestionCard
                      label="Effective date"
                      value={suggestions.effective_date.value}
                      status={suggestions.effective_date.status}
                      reason={suggestions.effective_date.reason}
                    />
                    <SuggestionCard
                      label="Expiration date"
                      value={suggestions.expiration_date.value}
                      status={suggestions.expiration_date.status}
                      reason={suggestions.expiration_date.reason}
                    />
                    <SuggestionCard
                      label="Client"
                      value={suggestions.client.value}
                      status={suggestions.client.status}
                      reason={suggestions.client.reason}
                    >
                      <p className="mt-2 text-sm text-slate-700">
                      Detected:{" "}
                      {suggestions.client.value || "No value suggested"}
                      </p>
                      <label className="mt-2 block text-xs font-medium text-slate-600">
                      Client name to review
                        <input
                          className={`${inputClassName} bg-white`}
                          type="text"
                          maxLength={255}
                          value={clientSuggestionName}
                          onChange={(event) =>
                            setClientSuggestionName(event.target.value)
                          }
                        />
                      </label>
                      <p className="mt-2 text-xs leading-5 text-slate-500">
                        Review only. This name will not be matched to a client
                        record automatically.
                      </p>
                    </SuggestionCard>
                  </div>
                </div>
              </div>
            </section>
          )}

          <form onSubmit={submitContract} className="mt-5 space-y-5">
            <section
              aria-labelledby="metadata-heading"
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
            >
              <div className="flex items-start gap-3">
                <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700">
                  3
                </span>
                <div className="min-w-0 flex-1">
                  <h2
                    id="metadata-heading"
                    className="text-base font-semibold text-slate-950"
                  >
                    Confirm contract details
                  </h2>
                  <p className="mt-1 text-sm leading-6 text-slate-600">
                    Confirm or edit the fields below. The document is uploaded
                    only when you create the contract.
                  </p>

                  {lookupsError && (
                    <div
                      role="alert"
                      className="mt-4 flex flex-col gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <p>
                        Client, category, and tag options could not all be
                        loaded: {lookupsError}
                      </p>
                      <button
                        type="button"
                        onClick={retryLookups}
                        className="shrink-0 rounded-md border border-amber-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-amber-100"
                      >
                        Retry options
                      </button>
                    </div>
                  )}

                  <div className="mt-5 grid gap-4 sm:grid-cols-2">
                    <label className="text-sm font-medium text-slate-700 sm:col-span-2">
                      Contract title <span aria-hidden="true">*</span>
                      <div className="mb-1 mt-1 flex items-center justify-between gap-2">
                        <span className="text-xs font-normal text-slate-500">
                          {fieldOrigin(
                            suggestions?.title,
                            metadata.title,
                          )}
                        </span>
                        <span className="text-xs font-normal text-slate-400">
                          Required
                        </span>
                      </div>
                      <input
                        className={inputClassName}
                        type="text"
                        autoComplete="off"
                        maxLength={500}
                        required
                        value={metadata.title}
                        onChange={(event) =>
                          updateMetadata("title", event.target.value)
                        }
                      />
                      {suggestions?.title.reason && (
                        <span className="mt-1 block text-xs font-normal text-slate-500">
                          {suggestions.title.reason}
                        </span>
                      )}
                    </label>

                    <label className="text-sm font-medium text-slate-700 sm:col-span-2">
                      Client
                      <span className="mt-1 block text-xs font-normal text-slate-500">
                        Optional. Select an existing client explicitly.
                      </span>
                      <select
                        className={inputClassName}
                        value={metadata.clientId}
                        disabled={lookupsLoading || Boolean(lookupsError)}
                        onChange={(event) =>
                          updateMetadata("clientId", event.target.value)
                        }
                      >
                        <option value="">
                          {lookupsLoading
                            ? "Loading clients…"
                            : lookupsError
                              ? "Client options unavailable"
                              : "No client selected"}
                        </option>
                        {clients.map((client) => (
                          <option key={client.id} value={client.id}>
                            {client.name}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="text-sm font-medium text-slate-700">
                      Effective date
                      <span className="mb-1 mt-1 block text-xs font-normal text-slate-500">
                        {fieldOrigin(
                          suggestions?.effective_date,
                          metadata.effectiveDate,
                        )}
                      </span>
                      <input
                        className={inputClassName}
                        type="date"
                        value={metadata.effectiveDate}
                        onChange={(event) =>
                          updateMetadata("effectiveDate", event.target.value)
                        }
                      />
                      {suggestions?.effective_date.reason && (
                        <span className="mt-1 block text-xs font-normal text-slate-500">
                          {suggestions.effective_date.reason}
                        </span>
                      )}
                    </label>

                    <label className="text-sm font-medium text-slate-700">
                      Expiration date
                      <span className="mb-1 mt-1 block text-xs font-normal text-slate-500">
                        {fieldOrigin(
                          suggestions?.expiration_date,
                          metadata.expirationDate,
                        )}
                      </span>
                      <input
                        className={inputClassName}
                        type="date"
                        value={metadata.expirationDate}
                        onChange={(event) =>
                          updateMetadata("expirationDate", event.target.value)
                        }
                      />
                      {suggestions?.expiration_date.reason && (
                        <span className="mt-1 block text-xs font-normal text-slate-500">
                          {suggestions.expiration_date.reason}
                        </span>
                      )}
                    </label>

                    <label className="text-sm font-medium text-slate-700">
                      Status <span aria-hidden="true">*</span>
                      <span className="mt-1 block text-xs font-normal text-slate-500">
                        Required; assign manually.
                      </span>
                      <select
                        className={inputClassName}
                        required
                        value={metadata.status}
                        onChange={(event) =>
                          updateMetadata(
                            "status",
                            event.target.value as ContractStatus | "",
                          )
                        }
                      >
                        <option value="">Select a status</option>
                        {statuses.map((status) => (
                          <option key={status} value={status}>
                            {status}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="text-sm font-medium text-slate-700">
                      Category
                      <span className="mt-1 block text-xs font-normal text-slate-500">
                        Optional.
                      </span>
                      <select
                        className={inputClassName}
                        value={metadata.categoryId}
                        disabled={lookupsLoading || Boolean(lookupsError)}
                        onChange={(event) =>
                          updateMetadata("categoryId", event.target.value)
                        }
                      >
                        <option value="">
                          {lookupsLoading
                            ? "Loading categories…"
                            : lookupsError
                              ? "Category options unavailable"
                              : "No category selected"}
                        </option>
                        {categories.map((category) => (
                          <option key={category.id} value={category.id}>
                            {category.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  <fieldset className="mt-5">
                    <legend className="text-sm font-medium text-slate-700">
                      Tags <span className="font-normal text-slate-500">(optional)</span>
                    </legend>
                    {lookupsLoading ? (
                      <p className="mt-2 text-sm text-slate-500">
                        Loading tags…
                      </p>
                    ) : lookupsError ? (
                      <p className="mt-2 text-sm text-slate-500">
                        Tag options are unavailable until they load.
                      </p>
                    ) : tags.length > 0 ? (
                      <div className="mt-3 flex flex-wrap gap-2">
                        {tags.map((tag) => {
                          const checked = metadata.tagIds.includes(tag.id);
                          return (
                            <label
                              key={tag.id}
                              className={`inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-2 text-xs font-medium transition ${
                                checked
                                  ? "border-slate-800 bg-slate-800 text-white"
                                  : "border-slate-200 bg-white text-slate-700 hover:border-slate-400"
                              }`}
                            >
                              <input
                                type="checkbox"
                                className="sr-only"
                                checked={checked}
                                onChange={() => toggleTag(tag.id)}
                              />
                              {tag.name}
                            </label>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="mt-2 text-sm text-slate-500">
                        No tags are available.
                      </p>
                    )}
                  </fieldset>
                </div>
              </div>
            </section>

            {submitError && (
              <div
                role="alert"
                className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
              >
                <p className="font-semibold">Contract could not be created</p>
                <p className="mt-1">{submitError}</p>
              </div>
            )}

            <div className="flex flex-col-reverse justify-end gap-3 sm:flex-row sm:items-center">
              <p className="mr-auto text-xs text-slate-500">
                Creating the contract uploads and preserves this document.
              </p>
              <button
                type="submit"
                disabled={submitting || lookupsLoading}
                className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-700 focus:outline-none focus:ring-2 focus:ring-slate-400 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting ? "Creating contract…" : "Create contract"}
              </button>
            </div>
          </form>
        </>
      )}
    </div>
  );
}

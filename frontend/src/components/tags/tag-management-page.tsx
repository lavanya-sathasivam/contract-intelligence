"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import { getContracts, updateContractTags } from "@/lib/api/contracts";
import { createTag, getTags } from "@/lib/api/resources";
import type { ContractRead, TagRead } from "@/lib/api/types";

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The request could not be completed.";
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium" }).format(date);
}

function contractLabel(contract: ContractRead): string {
  return `${contract.title} · #${contract.id}`;
}

export function TagManagementPage() {
  const [tags, setTags] = useState<TagRead[]>([]);
  const [tagsLoading, setTagsLoading] = useState(true);
  const [tagsError, setTagsError] = useState<string | null>(null);
  const [tagsReloadKey, setTagsReloadKey] = useState(0);
  const [contracts, setContracts] = useState<ContractRead[]>([]);
  const [contractsLoading, setContractsLoading] = useState(true);
  const [contractsError, setContractsError] = useState<string | null>(null);
  const [contractsReloadKey, setContractsReloadKey] = useState(0);
  const [newName, setNewName] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [createValidationError, setCreateValidationError] = useState<
    string | null
  >(null);
  const [createSuccess, setCreateSuccess] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const createInProgressRef = useRef(false);
  const [selectedContractId, setSelectedContractId] = useState("");
  const [selectedTagIds, setSelectedTagIds] = useState<number[]>([]);
  const [assignmentError, setAssignmentError] = useState<string | null>(null);
  const [assignmentSuccess, setAssignmentSuccess] = useState<string | null>(
    null,
  );
  const [assigning, setAssigning] = useState(false);
  const assignInProgressRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getTags(controller.signal)
      .then((results) => {
        if (active) setTags(results);
      })
      .catch((error: unknown) => {
        if (active && !controller.signal.aborted) {
          setTagsError(messageFrom(error));
        }
      })
      .finally(() => {
        if (active) setTagsLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [tagsReloadKey]);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getContracts({}, controller.signal)
      .then((results) => {
        if (active) setContracts(results);
      })
      .catch((error: unknown) => {
        if (active && !controller.signal.aborted) {
          setContractsError(messageFrom(error));
        }
      })
      .finally(() => {
        if (active) setContractsLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [contractsReloadKey]);

  async function submitTag(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (createInProgressRef.current) return;

    const cleanName = newName.trim();
    if (!cleanName) {
      setCreateValidationError("Enter a tag name.");
      return;
    }
    if (cleanName.length > 100) {
      setCreateValidationError("Tag names must be 100 characters or fewer.");
      return;
    }

    createInProgressRef.current = true;
    setCreating(true);
    setCreateValidationError(null);
    setCreateError(null);
    setCreateSuccess(null);
    try {
      const created = await createTag({ name: cleanName });
      setTags((current) =>
        [...current, created].sort((first, second) =>
          first.name.localeCompare(second.name),
        ),
      );
      setNewName("");
      setCreateSuccess(`${created.name} was created.`);
    } catch (error: unknown) {
      setCreateError(messageFrom(error));
    } finally {
      createInProgressRef.current = false;
      setCreating(false);
    }
  }

  const selectedContract =
    contracts.find((contract) => String(contract.id) === selectedContractId) ??
    null;

  function chooseContract(contractId: string) {
    const selected =
      contracts.find((contract) => String(contract.id) === contractId) ?? null;
    setSelectedContractId(contractId);
    setSelectedTagIds(selected?.tags.map((tag) => tag.id) ?? []);
    setAssignmentError(null);
    setAssignmentSuccess(null);
  }

  function toggleTag(tagId: number) {
    setSelectedTagIds((current) =>
      current.includes(tagId)
        ? current.filter((selectedId) => selectedId !== tagId)
        : [...current, tagId],
    );
    setAssignmentError(null);
    setAssignmentSuccess(null);
  }

  async function saveAssignments(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedContract || assignInProgressRef.current) return;

    assignInProgressRef.current = true;
    setAssigning(true);
    setAssignmentError(null);
    setAssignmentSuccess(null);
    try {
      const updated = await updateContractTags(selectedContract.id, {
        tag_ids: selectedTagIds,
      });
      setContracts((current) =>
        current.map((contract) =>
          contract.id === updated.id ? updated : contract,
        ),
      );
      setSelectedTagIds(updated.tags.map((tag) => tag.id));
      setAssignmentSuccess(
        `Tags for ${updated.title} were updated successfully.`,
      );
    } catch (error: unknown) {
      setAssignmentError(messageFrom(error));
    } finally {
      assignInProgressRef.current = false;
      setAssigning(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl">
      <header className="mb-7">
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
          Contract management
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
          Tags
        </h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Create tags and manage the tags assigned to each contract.
        </p>
      </header>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <h2 className="text-base font-semibold text-slate-950">Add a tag</h2>
        <form
          noValidate
          onSubmit={submitTag}
          className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end"
        >
          <label className="block flex-1">
            <span className="text-sm font-medium text-slate-800">
              Tag name *
            </span>
            <input
              required
              maxLength={100}
              value={newName}
              onChange={(event) => {
                setNewName(event.target.value);
                setCreateValidationError(null);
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
            {creating ? "Creating…" : "Create tag"}
          </button>
        </form>
        {createValidationError && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            {createValidationError}
          </p>
        )}
        {createError && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            Tag could not be created: {createError}
          </p>
        )}
        {createSuccess && (
          <p role="status" className="mt-3 text-sm text-emerald-800">
            {createSuccess}
          </p>
        )}
      </section>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <section
          aria-labelledby="tag-list-heading"
          aria-busy={tagsLoading}
          className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
        >
          <div className="border-b border-slate-100 p-5 sm:p-6">
            <h2
              id="tag-list-heading"
              className="text-base font-semibold text-slate-950"
            >
              Tag list
            </h2>
            <p className="mt-1 text-sm text-slate-500" aria-live="polite">
              {tagsLoading
                ? "Loading tags…"
                : `${tags.length} ${tags.length === 1 ? "tag" : "tags"}`}
            </p>
          </div>
          {tagsError ? (
            <div role="alert" className="p-5 text-sm text-rose-700">
              <p>Tags could not be loaded: {tagsError}</p>
              <button
                type="button"
                onClick={() => {
                  setTagsLoading(true);
                  setTagsError(null);
                  setTagsReloadKey((key) => key + 1);
                }}
                className="mt-3 font-semibold underline underline-offset-4"
              >
                Try again
              </button>
            </div>
          ) : tagsLoading ? (
            <div role="status" className="p-8 text-center text-sm text-slate-600">
              Loading tags…
            </div>
          ) : tags.length === 0 ? (
            <div className="px-5 py-10 text-center">
              <h3 className="text-sm font-semibold text-slate-900">
                No tags yet
              </h3>
              <p className="mt-2 text-sm text-slate-500">
                Create a tag to make it available for contract assignments.
              </p>
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {tags.map((tag) => (
                <li
                  key={tag.id}
                  className="flex items-center justify-between gap-3 px-5 py-4"
                >
                  <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
                    {tag.name}
                  </span>
                  <span className="text-xs text-slate-500">
                    Added {formatDate(tag.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section
          aria-labelledby="tag-assignment-heading"
          aria-busy={contractsLoading || tagsLoading}
          className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
        >
          <h2
            id="tag-assignment-heading"
            className="text-base font-semibold text-slate-950"
          >
            Assign tags to a contract
          </h2>
          <p className="mt-1 text-sm leading-6 text-slate-600">
            Select the complete set of tags for a contract. Uncheck a tag to
            remove it.
          </p>

          {contractsError ? (
            <div role="alert" className="mt-4 text-sm text-rose-700">
              <p>Contracts could not be loaded: {contractsError}</p>
              <button
                type="button"
                onClick={() => {
                  setContractsLoading(true);
                  setContractsError(null);
                  setContractsReloadKey((key) => key + 1);
                }}
                className="mt-3 font-semibold underline underline-offset-4"
              >
                Try again
              </button>
            </div>
          ) : contractsLoading ? (
            <p role="status" className="mt-4 text-sm text-slate-600">
              Loading contracts…
            </p>
          ) : contracts.length === 0 ? (
            <p className="mt-4 rounded-lg bg-slate-50 p-4 text-sm text-slate-600">
              No contracts are available for tag assignment.
            </p>
          ) : (
            <>
              <label className="mt-4 block">
                <span className="text-sm font-medium text-slate-800">
                  Contract
                </span>
                <select
                  value={selectedContractId}
                  onChange={(event) => chooseContract(event.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                >
                  <option value="">Select a contract</option>
                  {contracts.map((contract) => (
                    <option key={contract.id} value={contract.id}>
                      {contractLabel(contract)}
                    </option>
                  ))}
                </select>
              </label>

              {selectedContract && (
                <form noValidate onSubmit={saveAssignments} className="mt-5">
                  <p className="text-sm font-medium text-slate-800">
                    Assigned tags
                  </p>
                  {tagsError ? (
                    <p role="alert" className="mt-2 text-sm text-rose-700">
                      Tag options are unavailable: {tagsError}
                    </p>
                  ) : tagsLoading ? (
                    <p role="status" className="mt-2 text-sm text-slate-600">
                      Loading tags…
                    </p>
                  ) : tags.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">
                      Create a tag before assigning tags to this contract.
                    </p>
                  ) : (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {tags.map((tag) => {
                        const checked = selectedTagIds.includes(tag.id);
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
                              disabled={assigning || tagsLoading}
                              onChange={() => toggleTag(tag.id)}
                            />
                            {tag.name}
                          </label>
                        );
                      })}
                    </div>
                  )}

                  {assignmentError && (
                    <p role="alert" className="mt-3 text-sm text-rose-700">
                      Tags could not be updated: {assignmentError}
                    </p>
                  )}
                  {assignmentSuccess && (
                    <p role="status" className="mt-3 text-sm text-emerald-800">
                      {assignmentSuccess}
                    </p>
                  )}
                  <div className="mt-5 flex flex-wrap items-center gap-3">
                    <button
                      type="submit"
                      disabled={assigning || tagsLoading || Boolean(tagsError)}
                      className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {assigning ? "Saving tags…" : "Save tag assignments"}
                    </button>
                    <Link
                      href={`/contracts/${selectedContract.id}`}
                      className="text-sm font-semibold text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-950"
                    >
                      View contract
                    </Link>
                  </div>
                </form>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}

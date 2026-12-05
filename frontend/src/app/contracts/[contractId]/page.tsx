"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { getContract } from "@/lib/api/contracts";
import type { ContractRead } from "@/lib/api/types";
import { ContractStatusBadge } from "@/components/contracts/contract-status-badge";

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${value}T00:00:00Z`));
}

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The contract could not be loaded.";
}

function ContractDetailsContent() {
  const { contractId: rawContractId } = useParams<{ contractId: string }>();
  const contractId = Number(rawContractId);
  const validId = Number.isSafeInteger(contractId) && contractId > 0;
  const [contract, setContract] = useState<ContractRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!validId) return;

    const controller = new AbortController();
    let active = true;
    getContract(contractId, controller.signal)
      .then((result) => {
        if (active) setContract(result);
      })
      .catch((requestError: unknown) => {
        if (active && !controller.signal.aborted) {
          setError(messageFrom(requestError));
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

  if (!validId || error) {
    return (
      <section
        role="alert"
        className="mx-auto max-w-3xl rounded-xl border border-rose-200 bg-white p-6 shadow-sm"
      >
        <h1 className="text-xl font-semibold text-slate-950">
          Contract details unavailable
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          {validId ? error : "The contract ID is invalid."}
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

  if (loading || !contract) {
    return (
      <div role="status" className="py-16 text-center text-sm text-slate-600">
        Loading contract details…
      </div>
    );
  }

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
          <ContractStatusBadge status={contract.status} />
        </div>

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
      </section>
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

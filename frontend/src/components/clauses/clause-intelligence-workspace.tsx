"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import {
  getContract,
  getContractVersionClauseReviews,
  getContractVersionClauses,
  getContractVersions,
  runContractVersionClauseAnalysis,
  saveContractClauseReview,
} from "@/lib/api/contracts";
import type {
  ClauseReviewStatus,
  ContractClauseRead,
  ContractClauseReviewRead,
  ContractRead,
  ContractVersionClauseStatusRead,
  ContractVersionClauseReviewsRead,
  ContractVersionRead,
} from "@/lib/api/types";

const categories = [
  "Definitions",
  "Parties",
  "Scope of Services",
  "Payment",
  "Term and Renewal",
  "Termination",
  "Confidentiality",
  "Intellectual Property",
  "Indemnification",
  "Limitation of Liability",
  "Warranties",
  "Representations",
  "Governing Law",
  "Dispute Resolution",
  "Force Majeure",
  "Assignment",
  "Data Protection",
  "Notices",
  "Miscellaneous",
  "Unclassified",
] as const;

type ReviewFilter = "all" | "not_reviewed" | ClauseReviewStatus;
type ClauseFilters = {
  search: string;
  category: string;
  classification: string;
  review: ReviewFilter;
};

const emptyFilters: ClauseFilters = {
  search: "",
  category: "all",
  classification: "all",
  review: "all",
};
const CLAUSE_ROW_HEIGHT = 88;
const EMPTY_CLAUSES: ContractClauseRead[] = [];

function errorMessage(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return "The request could not be completed.";
}

function currentReviewMap(
  result: ContractVersionClauseReviewsRead | null,
): Map<number, ContractClauseReviewRead> {
  return new Map((result?.clauses ?? []).map((item) => [item.clause_id, item]));
}

function correctedValue<T>(
  review: ContractClauseReviewRead | undefined,
  key: string,
  original: T,
): T {
  if (!review || !Object.hasOwn(review.corrections, key)) return original;
  return review.corrections[key] as T;
}

function reviewParentDraft(
  review: ContractClauseReviewRead | undefined,
): string {
  if (!review || !Object.hasOwn(review.corrections, "parent_clause_id")) {
    return "__automated__";
  }
  const value = review.corrections.parent_clause_id;
  return value === null ? "" : String(value);
}

function StatusBadge({ value }: { value: string }) {
  const style =
    value === "completed" || value === "reviewed"
      ? "bg-emerald-100 text-emerald-800"
      : value === "failed" || value === "needs_review"
        ? "bg-rose-100 text-rose-800"
        : value === "processing"
          ? "bg-sky-100 text-sky-800"
          : value === "superseded"
            ? "bg-slate-200 text-slate-700"
            : "bg-amber-100 text-amber-900";
  return (
    <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${style}`}>
      {value.replaceAll("_", " ")}
    </span>
  );
}

export function ClauseIntelligenceWorkspace({
  contractId,
  versionId,
}: {
  contractId: number;
  versionId: number;
}) {
  const router = useRouter();
  const [contract, setContract] = useState<ContractRead | null>(null);
  const [version, setVersion] = useState<ContractVersionRead | null>(null);
  const [versions, setVersions] = useState<ContractVersionRead[]>([]);
  const [status, setStatus] = useState<ContractVersionClauseStatusRead | null>(null);
  const [reviews, setReviews] = useState<ContractVersionClauseReviewsRead | null>(null);
  const [selectedAnalysisId, setSelectedAnalysisId] = useState<number | null>(null);
  const [selectedClauseId, setSelectedClauseId] = useState<number | null>(null);
  const [filters, setFilters] = useState<ClauseFilters>(emptyFilters);
  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const [scrollTop, setScrollTop] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingReviews, setLoadingReviews] = useState(false);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const clauseListRef = useRef<HTMLDivElement>(null);
  const validIds = Number.isSafeInteger(contractId) && contractId > 0 &&
    Number.isSafeInteger(versionId) && versionId > 0;

  const analysisHistory = status?.analysis_history ?? [];
  const selectedAnalysis = analysisHistory.find((item) => item.id === selectedAnalysisId) ??
    (status?.current_analysis?.id === selectedAnalysisId ? status.current_analysis : null);
  const isCurrentAnalysis = Boolean(
    selectedAnalysis &&
    status?.current_analysis?.id === selectedAnalysis.id &&
    selectedAnalysis.status === "completed",
  );
  const clauses = selectedAnalysis?.clauses ?? EMPTY_CLAUSES;
  const selectedReviews = reviews?.analysis_id === selectedAnalysis?.id ? reviews : null;
  const reviewByClause = useMemo(() => currentReviewMap(selectedReviews), [selectedReviews]);
  const selectedClause = clauses.find((item) => item.id === selectedClauseId) ?? null;
  const selectedReview = selectedClause ? reviewByClause.get(selectedClause.id) : undefined;

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    async function load() {
      setLoading(true);
      setPageError(null);
      setAnalysisError(null);
      setStatus(null);
      setReviews(null);
      setSelectedClauseId(null);
      try {
        if (!validIds) throw new Error("The contract or version ID is invalid.");
        const [loadedContract, loadedVersions] = await Promise.all([
          getContract(contractId, controller.signal),
          getContractVersions(contractId, controller.signal),
        ]);
        const selectedVersion = loadedVersions.find((item) => item.id === versionId);
        if (!selectedVersion) throw new Error("This version does not belong to the requested contract.");
        if (!active) return;
        setContract(loadedContract);
        setVersions([...loadedVersions].sort((a, b) => a.version_number - b.version_number));
        setVersion(selectedVersion);
        if (selectedVersion.processing_status !== "completed") return;
        try {
          const loadedStatus = await getContractVersionClauses(
            contractId,
            versionId,
            controller.signal,
          );
          if (!active) return;
          setStatus(loadedStatus);
          const selected = loadedStatus.current_analysis ??
            loadedStatus.analysis_history[0] ?? null;
          setSelectedAnalysisId(selected?.id ?? null);
          if (loadedStatus.status === "failed") {
            setAnalysisError(loadedStatus.failure_detail ?? "The latest analysis attempt failed.");
          }
        } catch (error: unknown) {
          if (active) setAnalysisError(errorMessage(error));
        }
      } catch (error: unknown) {
        if (active) setPageError(errorMessage(error));
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, versionId, validIds, reloadKey]);

  useEffect(() => {
    const analysisId = selectedAnalysis?.id;
    if (!analysisId || clauses.length === 0) return;
    const controller = new AbortController();
    let active = true;
    void Promise.resolve().then(() => {
      if (active) {
        setLoadingReviews(true);
        setReviewError(null);
      }
      return getContractVersionClauseReviews(contractId, versionId, analysisId, controller.signal);
    })
      .then((result) => {
        if (active) setReviews(result);
      })
      .catch((error: unknown) => {
        if (active) setReviewError(errorMessage(error));
      })
      .finally(() => {
        if (active) setLoadingReviews(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, versionId, selectedAnalysis?.id, clauses.length]);

  const reviewList = selectedReviews?.clauses ?? [];
  const allChildren = useMemo(() => {
    const map = new Map<number | null, ContractClauseRead[]>();
    for (const clause of clauses) {
      const parentId = correctedValue(
        reviewByClause.get(clause.id),
        "parent_clause_id",
        clause.parent_clause_id,
      );
      map.set(parentId, [...(map.get(parentId) ?? []), clause]);
    }
    for (const values of map.values()) values.sort((a, b) => a.source_order - b.source_order);
    return map;
  }, [clauses, reviewByClause]);
  const matchedClauseIds = useMemo(() => {
    const matching = new Set<number>();
    for (const clause of clauses) {
      const review = reviewByClause.get(clause.id);
      const category = correctedValue(review, "category", clause.category);
      const correctedHeading = correctedValue(review, "heading", clause.heading);
      const correctedText = correctedValue(review, "corrected_text", clause.text);
      const reviewStatus = review?.review_status ?? "not_reviewed";
      const search = filters.search.trim().toLowerCase();
      const searchableText = [
        clause.clause_number,
        clause.heading,
        clause.text,
        category,
        correctedHeading,
        correctedText,
      ].filter(Boolean).join(" ").toLowerCase();
      const searchMatch = search.length === 0 || searchableText.includes(search);
      const categoryMatch = filters.category === "all" || category === filters.category;
      const classificationMatch = filters.classification === "all" ||
        clause.classification_status === filters.classification;
      const reviewMatch = filters.review === "all" || reviewStatus === filters.review;
      if (searchMatch && categoryMatch && classificationMatch && reviewMatch) matching.add(clause.id);
    }
    const withAncestors = new Set(matching);
    const byId = new Map(clauses.map((clause) => [clause.id, clause]));
    for (const id of matching) {
      const clause = byId.get(id);
      let parent = clause
        ? correctedValue(reviewByClause.get(id), "parent_clause_id", clause.parent_clause_id)
        : null;
      const seen = new Set<number>();
      while (parent !== null && !seen.has(parent)) {
        seen.add(parent);
        withAncestors.add(parent);
        const parentClause = byId.get(parent);
        parent = parentClause
          ? correctedValue(reviewByClause.get(parent), "parent_clause_id", parentClause.parent_clause_id)
          : null;
      }
    }
    return withAncestors;
  }, [clauses, filters, reviewByClause]);
  const visibleRows = useMemo(() => {
    const rows: { clause: ContractClauseRead; depth: number }[] = [];
    const visit = (parentId: number | null, depth: number) => {
      for (const clause of allChildren.get(parentId) ?? []) {
        if (!matchedClauseIds.has(clause.id)) continue;
        rows.push({ clause, depth });
        if (expanded[clause.id] !== false) visit(clause.id, depth + 1);
      }
    };
    visit(null, 0);
    // Orphaned or malformed historical references are still visible in source order.
    for (const clause of [...clauses].sort((a, b) => a.source_order - b.source_order)) {
      if (matchedClauseIds.has(clause.id) && !rows.some((row) => row.clause.id === clause.id)) {
        rows.push({ clause, depth: clause.hierarchy_level });
      }
    }
    return rows;
  }, [allChildren, clauses, expanded, matchedClauseIds]);
  const windowSize = 16;
  const firstVisibleRow = Math.max(0, Math.floor(scrollTop / CLAUSE_ROW_HEIGHT) - 2);
  const lastVisibleRow = Math.min(visibleRows.length, firstVisibleRow + windowSize);
  const windowedRows = visibleRows.slice(firstVisibleRow, lastVisibleRow);
  useEffect(() => {
    if (!selectedClause) return;
    const container = clauseListRef.current;
    if (!container) return;
    const rowIndex = visibleRows.findIndex((item) => item.clause.id === selectedClause.id);
    if (rowIndex >= 0) {
      setScrollTop(Math.max(0, rowIndex * CLAUSE_ROW_HEIGHT - container.clientHeight / 2));
    }
    // Focus the selected clause in the virtualized list after changing analyses.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedClauseId, selectedAnalysisId]);
  const childIds = new Set(clauses.map((item) => item.parent_clause_id).filter(
    (value): value is number => value !== null,
  ));
  const sourceCoverage = selectedAnalysis?.source_coverage ?? [];
  const uncoveredCharacters = sourceCoverage.reduce(
    (sum, item) => sum + item.uncovered_non_whitespace_char_count,
    0,
  );

  async function loadAgain() {
    setReloadKey((value) => value + 1);
  }

  async function runAnalysis() {
    if (!version || running) return;
    setRunning(true);
    setAnalysisError(null);
    try {
      const result = await runContractVersionClauseAnalysis(
        contractId,
        versionId,
        status?.status === "failed",
      );
      setStatus(result);
      const chosen = result.current_analysis ?? result.analysis_history[0] ?? null;
      setSelectedAnalysisId(chosen?.id ?? null);
      setAnalysisError(result.status === "failed" ? result.failure_detail : null);
    } catch (error: unknown) {
      setAnalysisError(errorMessage(error));
      try {
        setStatus(await getContractVersionClauses(contractId, versionId));
      } catch {
        // Preserve the initiating error; the status panel already offers another retry.
      }
    } finally {
      setRunning(false);
    }
  }

  async function saveReview(input: {
    review_status: ClauseReviewStatus;
    category: string | null;
    heading: string | null;
    parent_clause_id: number | null;
    corrected_text: string | null;
  }) {
    if (!selectedClause || !isCurrentAnalysis || saving) return;
    setSaving(true);
    setReviewError(null);
    try {
      await saveContractClauseReview(contractId, versionId, selectedClause.id, input);
      if (selectedAnalysis) {
        const refreshed = await getContractVersionClauseReviews(
          contractId,
          versionId,
          selectedAnalysis.id,
        );
        setReviews(refreshed);
      }
    } catch (error: unknown) {
      setReviewError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <div role="status" className="py-16 text-center text-sm text-slate-600">Loading Clause Intelligence workspace…</div>;
  }
  if (!validIds || pageError || !contract || !version) {
    return (
      <section role="alert" className="rounded-xl border border-rose-200 bg-white p-6">
        <h1 className="text-xl font-semibold text-slate-950">Clause workspace unavailable</h1>
        <p className="mt-2 text-sm text-rose-800">{pageError ?? "The selected contract version could not be loaded."}</p>
        <button type="button" onClick={() => void loadAgain()} className="mt-4 rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold">Try again</button>
      </section>
    );
  }

  const selectedReviewStatus = selectedReview?.review_status ?? "not_reviewed";
  const selectedCategory = selectedClause
    ? correctedValue(selectedReview, "category", selectedClause.category)
    : null;
  const selectedHeading = selectedClause
    ? correctedValue(selectedReview, "heading", selectedClause.heading)
    : null;
  const selectedText = selectedClause
    ? correctedValue(selectedReview, "corrected_text", selectedClause.text)
    : null;
  const selectedTreeDepth = selectedClause
    ? visibleRows.find((item) => item.clause.id === selectedClause.id)?.depth ?? selectedClause.hierarchy_level
    : 0;
  const reviewedClauseCount = reviewList.filter((item) => item.review_status === "reviewed").length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Link href={`/contracts/${contractId}`} className="text-sm font-medium text-slate-600 underline underline-offset-4">Back to contract</Link>
          <p className="mt-5 text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Clause Intelligence</p>
          <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">{contract.title}</h1>
          <p className="mt-2 text-sm text-slate-600">Version {version.version_number} · {version.original_filename}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href={`/contracts/${contractId}/versions/${versionId}/understanding`} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50">Document Understanding</Link>
          <label className="sr-only" htmlFor="clause-version">Select contract version</label>
          <select id="clause-version" aria-label="Select contract version" value={version.id} onChange={(event) => router.push(`/contracts/${contractId}/versions/${event.target.value}/clauses`)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
            {versions.map((item) => <option key={item.id} value={item.id}>Version {item.version_number} · {item.original_filename}</option>)}
          </select>
        </div>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="analysis-status-heading">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 id="analysis-status-heading" className="font-semibold text-slate-950">Analysis lifecycle</h2>
            <p className="mt-1 text-sm text-slate-600">Latest attempt: <StatusBadge value={status?.status ?? (version.processing_status === "completed" ? "pending" : version.processing_status)} /></p>
          </div>
          {version.processing_status === "completed" && !running && (!status?.current_analysis || status.status === "failed") && (
            <button type="button" onClick={() => void runAnalysis()} className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700">{status?.status === "failed" ? "Retry analysis" : "Run clause analysis"}</button>
          )}
          {running && <StatusBadge value="processing" />}
        </div>
        {status?.current_analysis && (
          <p className="mt-3 text-sm text-emerald-800">Current successful analysis #{status.current_analysis.id} uses extraction #{status.current_analysis.source_extraction_id}.</p>
        )}
        {analysisError && <p role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{analysisError}</p>}
        {version.processing_status !== "completed" && <p className="mt-3 text-sm text-slate-600">Complete document extraction before running clause analysis.</p>}
        {status && status.analysis_history.length > 0 && (
          <label className="mt-4 block max-w-lg">
            <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Analysis history</span>
            <select aria-label="Select clause analysis" value={selectedAnalysisId ?? ""} onChange={(event) => { setSelectedAnalysisId(Number(event.target.value)); setSelectedClauseId(null); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
              {status.analysis_history.map((item) => <option key={item.id} value={item.id}>Analysis #{item.id} · {item.status} · extraction #{item.source_extraction_id}{status.current_analysis?.id === item.id ? " · current" : ""}</option>)}
            </select>
          </label>
        )}
      </section>

      {selectedAnalysis ? (
        <>
          {!isCurrentAnalysis && <div role="note" className="rounded-lg border border-slate-300 bg-slate-100 px-4 py-3 text-sm text-slate-700">This is a historical or superseded analysis. It is read-only.</div>}
          <section className="grid gap-5 xl:grid-cols-[minmax(340px,0.8fr)_minmax(0,1.2fr)]">
            <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
              <div className="border-b border-slate-100 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-semibold text-slate-950">Clause outline</h2>
                  <span className="text-xs text-slate-500">{clauses.length} segments · {reviewedClauseCount} reviewed</span>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-1 2xl:grid-cols-4">
                  <label className="text-xs font-medium text-slate-600">Search
                    <input aria-label="Search clauses" type="search" value={filters.search} onChange={(event) => setFilters((value) => ({ ...value, search: event.target.value }))} placeholder="Number, heading or text" className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs" />
                  </label>
                  <label className="text-xs font-medium text-slate-600">Category
                    <select aria-label="Filter by category" value={filters.category} onChange={(event) => setFilters((value) => ({ ...value, category: event.target.value }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All categories</option>{categories.map((item) => <option key={item}>{item}</option>)}
                    </select>
                  </label>
                  <label className="text-xs font-medium text-slate-600">Classification
                    <select aria-label="Filter by classification status" value={filters.classification} onChange={(event) => setFilters((value) => ({ ...value, classification: event.target.value }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All statuses</option><option value="classified">Classified</option><option value="unclassified">Unclassified</option>
                    </select>
                  </label>
                  <label className="text-xs font-medium text-slate-600">Review
                    <select aria-label="Filter by review status" value={filters.review} onChange={(event) => setFilters((value) => ({ ...value, review: event.target.value as ReviewFilter }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All review states</option><option value="not_reviewed">Not reviewed</option><option value="reviewed">Reviewed</option><option value="needs_review">Needs further review</option>
                    </select>
                  </label>
                </div>
              </div>
              {clauses.length === 0 ? <p className="p-6 text-sm text-slate-600">This analysis has no clause segments.</p> : (
                <div ref={clauseListRef} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)} role="tree" aria-label="Clause hierarchy" className="h-[560px] overflow-y-auto p-2">
                  {visibleRows.length === 0 ? <p className="p-4 text-sm text-slate-600">No clauses match these filters.</p> : (
                    <>
                      <div aria-hidden="true" style={{ height: firstVisibleRow * CLAUSE_ROW_HEIGHT }} />
                      {windowedRows.map(({ clause, depth }) => {
                        const review = reviewByClause.get(clause.id);
                        const hasChildren = childIds.has(clause.id);
                        const isSelected = selectedClauseId === clause.id;
                        const heading = correctedValue(review, "heading", clause.heading);
                        const category = correctedValue(review, "category", clause.category);
                        return (
                          <div key={clause.id} role="treeitem" aria-level={Math.max(1, clause.hierarchy_level + 1)} aria-selected={isSelected} className={`flex h-[88px] items-stretch gap-1 rounded-lg ${isSelected ? "bg-slate-100" : "hover:bg-slate-50"}`}>
                            <div className="flex shrink-0 items-start pt-4" style={{ width: Math.min(depth * 14, 56) }}>
                              {hasChildren && <button type="button" aria-label={`${expanded[clause.id] === false ? "Expand" : "Collapse"} ${clause.clause_number ?? heading ?? "clause"}`} aria-expanded={expanded[clause.id] !== false} onClick={() => setExpanded((value) => ({ ...value, [clause.id]: value[clause.id] === false }))} className="rounded px-1 text-slate-500 hover:bg-slate-200">{expanded[clause.id] === false ? "▸" : "▾"}</button>}
                            </div>
                            <button type="button" onClick={() => setSelectedClauseId(clause.id)} className="min-w-0 flex-1 overflow-hidden py-2 pr-2 text-left" aria-label={`Select clause ${clause.clause_number ?? clause.source_order + 1}`}>
                              <span className="block truncate text-sm font-semibold text-slate-900">{clause.clause_number ? `${clause.clause_number} ` : ""}{heading || (clause.segment_type === "unassigned" ? "Unassigned text" : "Untitled clause")}</span>
                              <span className="mt-1 block truncate text-xs leading-5 text-slate-600">{clause.text}</span>
                              <span className="mt-1 flex flex-wrap gap-1.5"><span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">{category ?? clause.classification_status}</span><span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">{review?.review_status ?? "not reviewed"}</span>{clause.uncertain && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] text-amber-900">uncertain boundary</span>}</span>
                            </button>
                          </div>
                        );
                      })}
                      <div aria-hidden="true" style={{ height: Math.max(0, (visibleRows.length - lastVisibleRow) * CLAUSE_ROW_HEIGHT) }} />
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-5">
              <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="clause-detail-heading">
                <h2 id="clause-detail-heading" className="font-semibold text-slate-950">Clause evidence</h2>
                {!selectedClause ? <p className="mt-3 text-sm text-slate-600">Select a clause or unassigned segment to inspect its source and evidence.</p> : (
                  <>
                    <div className="mt-3 flex flex-wrap items-start justify-between gap-3">
                      <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Source order {selectedClause.source_order + 1} · Level {selectedTreeDepth + 1}</p><h3 className="mt-1 text-lg font-semibold text-slate-950">{selectedClause.clause_number ? `${selectedClause.clause_number} ` : ""}{selectedHeading ?? "Untitled clause"}</h3></div>
                      <StatusBadge value={selectedReviewStatus} />
                    </div>
                    {selectedReview && <div className="mt-4 rounded-lg border border-indigo-200 bg-indigo-50 p-3"><p className="text-xs font-semibold uppercase tracking-wide text-indigo-900">Lawyer correction · {selectedReview.history.length} saved event{selectedReview.history.length === 1 ? "" : "s"}</p><p className="mt-1 text-sm text-indigo-950">Corrected category: {String(selectedCategory ?? "No category correction")}</p></div>}
                    <div className="mt-4 grid gap-3 sm:grid-cols-2">
                      <Metric label="Automated category" value={selectedClause.category ?? "Unclassified"} />
                      <Metric label="Classification confidence" value={selectedClause.classification_confidence === null ? "Not assigned" : `${Math.round(selectedClause.classification_confidence * 100)}%`} />
                      <Metric label="Classification status" value={selectedClause.classification_status} />
                      <Metric label="Boundary confidence" value={`${Math.round(selectedClause.boundary_confidence * 100)}%`} />
                    </div>
                    <EvidenceLine label="Classification rule" value={selectedClause.classification_rule ?? "No classification rule"} />
                    <EvidenceLine label="Classification evidence" value={selectedClause.classification_evidence ?? "No supporting classification evidence."} />
                    <EvidenceLine label="Boundary rule" value={selectedClause.boundary_rule ?? "No boundary rule"} />
                    <EvidenceLine label="Boundary evidence" value={selectedClause.boundary_evidence ?? "No boundary evidence."} />
                    {(selectedClause.uncertain || selectedClause.boundary_uncertainty_reason) && <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Boundary uncertainty: {selectedClause.boundary_uncertainty_reason ?? "The clause boundary is uncertain."}</p>}
                    {selectedClause.segment_type === "unassigned" && <p role="note" className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">This source text was retained but not assigned to a confirmed clause.</p>}
                    <div className="mt-4 rounded-lg bg-slate-50 p-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Original extracted clause text</p><pre className="mt-2 whitespace-pre-wrap break-words font-sans text-sm leading-6 text-slate-800">{selectedClause.text}</pre></div>
                    {selectedText !== selectedClause.text && <div className="mt-3 rounded-lg border border-indigo-200 bg-indigo-50 p-4"><p className="text-xs font-semibold uppercase tracking-wide text-indigo-900">Lawyer-corrected text representation</p><pre className="mt-2 whitespace-pre-wrap break-words font-sans text-sm leading-6 text-indigo-950">{selectedText}</pre></div>}
                    <div className="mt-4"><h3 className="text-sm font-semibold text-slate-900">Source references</h3>{selectedClause.source_spans.length === 0 ? <p className="mt-2 text-sm text-rose-800">No source spans are attached to this segment.</p> : <ol className="mt-2 space-y-2">{selectedClause.source_spans.map((span) => {
                      const source = sourceCoverage.find((item) => item.source_block_id === span.source_block_id);
                      return <li key={span.id} className="rounded-lg border border-slate-200 p-3 text-sm"><p className="font-medium text-slate-900">Block {source?.block_index !== undefined ? source.block_index + 1 : span.source_block_id}{span.page_number !== null ? ` · Page ${span.page_number}` : " · Page unavailable"}</p><p className="mt-1 text-xs text-slate-600">Original block text offsets: [{span.start_char}, {span.end_char}) · zero-based Unicode code points · source order {selectedClause.source_order + 1}</p></li>;
                    })}</ol>}</div>
                    {selectedReview?.history?.length ? <div className="mt-5 border-t border-slate-100 pt-4"><h3 className="text-sm font-semibold text-slate-900">Correction history</h3><ol className="mt-2 space-y-2">{[...selectedReview.history].reverse().map((event) => <li key={event.id} className="rounded-lg bg-slate-50 p-3 text-xs"><p className="font-medium text-slate-800">{event.review_status.replaceAll("_", " ")} · {new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(event.created_at))}</p><p className="mt-1 text-slate-600">Changed: {event.changed_fields.length ? event.changed_fields.join(", ") : "No field changes recorded"}</p></li>)}</ol></div> : null}
                  </>
                )}
              </section>

              {selectedClause && (
                <ReviewEditor
                  key={`${selectedClause.id}-${selectedReview?.history.length ?? 0}`}
                  clause={selectedClause}
                  clauses={clauses}
                  review={selectedReview}
                  enabled={isCurrentAnalysis}
                  loading={loadingReviews}
                  saving={saving}
                  error={reviewError}
                  onSave={saveReview}
                />
              )}
            </div>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="source-coverage-heading">
            <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="source-coverage-heading" className="font-semibold text-slate-950">Source coverage</h2><StatusBadge value={selectedAnalysis.source_coverage_status} /></div>
            <p className="mt-2 text-sm text-slate-600">{uncoveredCharacters} non-whitespace source characters are not represented by a clause or retained unassigned segment.</p>
            {selectedAnalysis.source_coverage_errors.length > 0 && <ul className="mt-3 list-inside list-disc text-sm text-rose-800">{selectedAnalysis.source_coverage_errors.map((item) => <li key={item}>{item}</li>)}</ul>}
            {selectedAnalysis.source_coverage.filter((item) => item.unassigned_ranges.length > 0 || item.uncovered_ranges.length > 0).map((block) => <p key={block.source_block_id} className="mt-2 text-xs text-slate-600">Block {block.block_index + 1}{block.page_number ? ` · page ${block.page_number}` : ""}: {block.unassigned_ranges.length} unassigned range(s), {block.uncovered_ranges.length} uncovered range(s).</p>)}
          </section>
        </>
      ) : (
        <section className="rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
          <h2 className="text-lg font-semibold text-slate-950">No clause analysis for this version</h2>
          <p className="mx-auto mt-2 max-w-xl text-sm text-slate-600">Run extraction in Document Understanding, then start clause analysis to create a source-linked outline.</p>
          <div className="mt-4 flex justify-center gap-3"><Link href={`/contracts/${contractId}/versions/${versionId}/understanding`} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium">Open Document Understanding</Link></div>
        </section>
      )}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return <div className="rounded-lg bg-slate-50 p-3"><p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p><p className="mt-1 text-sm font-medium capitalize text-slate-900">{value}</p></div>;
}

function EvidenceLine({ label, value }: { label: string; value: string }) {
  return <div className="mt-3"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p><p className="mt-1 whitespace-pre-wrap break-words text-sm leading-5 text-slate-700">{value}</p></div>;
}

function ReviewEditor({
  clause,
  clauses,
  review,
  enabled,
  loading,
  saving,
  error,
  onSave,
}: {
  clause: ContractClauseRead;
  clauses: ContractClauseRead[];
  review: ContractClauseReviewRead | undefined;
  enabled: boolean;
  loading: boolean;
  saving: boolean;
  error: string | null;
  onSave: (input: {
    review_status: ClauseReviewStatus;
    category: string | null;
    heading: string | null;
    parent_clause_id: number | null;
    corrected_text: string | null;
  }) => Promise<void>;
}) {
  const [reviewStatus, setReviewStatus] = useState<ClauseReviewStatus>(review?.review_status ?? "needs_review");
  const [category, setCategory] = useState<string>(correctedValue(review, "category", clause.category) ?? "");
  const [heading, setHeading] = useState<string>(correctedValue(review, "heading", clause.heading) ?? "");
  const [parentId, setParentId] = useState<string>(() => reviewParentDraft(review));
  const [text, setText] = useState<string>(correctedValue(review, "corrected_text", clause.text) ?? "");

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="lawyer-review-heading">
      <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 id="lawyer-review-heading" className="font-semibold text-slate-950">Lawyer review</h2><p className="mt-1 text-xs text-slate-500">Corrections are saved separately; original clause text and evidence remain unchanged.</p></div>{enabled && <StatusBadge value={review?.review_status ?? "not reviewed"} />}</div>
      {loading ? <p role="status" className="mt-4 text-sm text-slate-600">Loading review history…</p> : error ? <p role="alert" className="mt-4 text-sm text-rose-800">{error}</p> : null}
      {!enabled && <p role="note" className="mt-4 rounded-lg bg-slate-100 p-3 text-sm text-slate-700">Historical analysis is read-only.</p>}
      <form className="mt-4 space-y-3" onSubmit={(event) => { event.preventDefault(); void onSave({ review_status: reviewStatus, category: category || null, heading: heading.trim() || null, parent_clause_id: parentId === "__automated__" ? clause.parent_clause_id : parentId ? Number(parentId) : null, corrected_text: text.trim() || null }); }}>
        <fieldset disabled={!enabled || loading || saving} className="space-y-3 disabled:opacity-60">
          <label className="block text-xs font-semibold text-slate-700">Review status<select aria-label="Set clause review status" value={reviewStatus} onChange={(event) => setReviewStatus(event.target.value as ClauseReviewStatus)} className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"><option value="reviewed">Reviewed</option><option value="needs_review">Needs further review</option></select></label>
          <label className="block text-xs font-semibold text-slate-700">Corrected category<select value={category} onChange={(event) => setCategory(event.target.value)} className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"><option value="">Clear category</option>{categories.map((item) => <option key={item}>{item}</option>)}</select></label>
          <label className="block text-xs font-semibold text-slate-700">Corrected heading<input value={heading} onChange={(event) => setHeading(event.target.value)} maxLength={500} className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />{clause.heading !== null && <button type="button" onClick={() => setHeading(clause.heading ?? "")} className="mt-1 text-xs font-medium text-indigo-700 underline underline-offset-2">Use detected heading</button>}</label>
          <label className="block text-xs font-semibold text-slate-700">Corrected parent clause<select aria-label="Corrected parent clause" value={parentId} disabled={clause.segment_type === "unassigned"} onChange={(event) => setParentId(event.target.value)} className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"><option value="__automated__">Use automated hierarchy{clause.parent_clause_id ? ` (${clauses.find((item) => item.id === clause.parent_clause_id)?.clause_number ?? "parent clause"})` : " (top-level)"}</option><option value="">Top-level clause</option>{clauses.filter((item) => item.id !== clause.id && item.segment_type === "clause").map((item) => <option key={item.id} value={item.id}>{item.clause_number ? `${item.clause_number} ` : ""}{item.heading ?? item.text.slice(0, 72)}</option>)}</select></label>
          <label className="block text-xs font-semibold text-slate-700">Corrected text representation<textarea value={text} onChange={(event) => setText(event.target.value)} rows={5} maxLength={2_000_000} className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm leading-5" />{text !== clause.text && <button type="button" onClick={() => setText(clause.text)} className="mt-1 text-xs font-medium text-indigo-700 underline underline-offset-2">Use original extracted text</button>}</label>
        </fieldset>
        {error && <p role="alert" className="text-sm text-rose-800">Save failed: {error}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-xs text-slate-500">Reviewer identity is not captured by this application.</p><button type="submit" disabled={!enabled || loading || saving} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{saving ? "Saving review…" : "Save review"}</button></div>
      </form>
    </section>
  );
}

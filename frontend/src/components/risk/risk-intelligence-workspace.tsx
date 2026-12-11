"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import {
  getContract,
  getContractVersions,
  getContractVersionRiskAssessments,
  runContractVersionRiskAssessment,
  getContractVersionRiskFindings,
  getContractVersionRiskFindingReviews,
  saveContractRiskFindingReview,
} from "@/lib/api/contracts";
import type {
  ContractRead,
  ContractVersionRead,
  ContractVersionRiskAssessmentStatusRead,
  ContractRiskFindingRead,
  ContractRiskFindingReviewsRead,
  ContractRiskReviewInput,
  RiskReviewDecision,
  RiskProvisionalSeverity,
  RiskConfidence,
  RiskTaxonomyCategory,
} from "@/lib/api/types";

const CLAUSE_ROW_HEIGHT = 88;

const severityOrder: Record<RiskProvisionalSeverity, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
  unknown: 4,
};

const confidenceOrder: Record<RiskConfidence, number> = {
  strong: 0,
  moderate: 1,
};

const categoryLabels: Record<RiskTaxonomyCategory, string> = {
  liability_exclusions: "Liability Exclusions",
  indemnification: "Indemnification",
  termination_renewal: "Termination & Renewal",
  payment_financial_terms: "Payment & Financial Terms",
  warranties_remedies: "Warranties & Remedies",
  intellectual_property: "Intellectual Property",
  confidentiality_data_handling: "Confidentiality & Data Handling",
  dispute_resolution_governing_law: "Dispute Resolution & Governing Law",
};

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The request could not be completed.";
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function severityBadge(severity: RiskProvisionalSeverity) {
  const variants: Record<RiskProvisionalSeverity, string> = {
    critical: "bg-rose-100 text-rose-900",
    high: "bg-orange-100 text-orange-900",
    medium: "bg-amber-100 text-amber-900",
    low: "bg-emerald-100 text-emerald-900",
    unknown: "bg-slate-100 text-slate-700",
  };
  return (
    <span
      className={`rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium ${
        variants[severity]
      }`}
    >
      {severity}
    </span>
  );
}

function confidenceBadge(confidence: RiskConfidence) {
  return (
    <span
      className={
        confidence === "strong"
          ? "rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-900"
          : "rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-900"
      }
    >
      {confidence}
    </span>
  );
}

function reviewDecisionBadge(decision: RiskReviewDecision) {
  const variants: Record<RiskReviewDecision, string> = {
    confirmed: "bg-emerald-100 text-emerald-900",
    dismissed: "bg-rose-100 text-rose-900",
    needs_more_context: "bg-amber-100 text-amber-900",
  };
  return (
    <span
      className={`rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium ${variants[decision]}`}
    >
      {decision.replace("_", " ")}
    </span>
  );
}

function StatusBadge({ value }: { value: string }) {
  const variants: Record<string, string> = {
    pending: "bg-slate-100 text-slate-700",
    processing: "bg-blue-100 text-blue-900 animate-pulse",
    completed: "bg-emerald-100 text-emerald-900",
    failed: "bg-rose-100 text-rose-900",
    superseded: "bg-amber-100 text-amber-900",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${variants[value] ?? "bg-slate-100 text-slate-700"}`}
    >
      {value}
    </span>
  );
}

export function RiskIntelligenceWorkspace({
  contractId,
  versionId,
}: {
  contractId: number;
  versionId: number;
}) {
  const router = useRouter();
  const [contract, setContract] = useState<ContractRead | null>(null);
  const [versions, setVersions] = useState<ContractVersionRead[]>([]);
  const [version, setVersion] = useState<ContractVersionRead | null>(null);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [status, setStatus] = useState<ContractVersionRiskAssessmentStatusRead | null>(null);
  const [running, setRunning] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  const [selectedAssessmentId, setSelectedAssessmentId] = useState<number | null>(null);
  const [findings, setFindings] = useState<ContractRiskFindingRead[]>([]);
  const [loadingFindings, setLoadingFindings] = useState(false);
  const [findingsError, setFindingsError] = useState<string | null>(null);

  const [selectedFindingId, setSelectedFindingId] = useState<number | null>(null);
  const [reviews, setReviews] = useState<ContractRiskFindingReviewsRead | null>(null);
  const [loadingReviews, setLoadingReviews] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [filters, setFilters] = useState({
    search: "",
    category: "all" as string,
    severity: "all" as string,
    confidence: "all" as string,
    review: "all" as string,
  });

  const [expanded, setExpanded] = useState<Record<number, boolean>>({});
  const scrollTop = useRef(0);

  const validIds = Number.isSafeInteger(contractId) && contractId > 0 && Number.isSafeInteger(versionId) && versionId > 0;

  useEffect(() => {
    if (!validIds) return;
    const controller = new AbortController();
    let active = true;
    async function load() {
      try {
        setLoading(true);
        const [contractResult, versionsResult] = await Promise.all([
          getContract(contractId, controller.signal),
          getContractVersions(contractId, controller.signal),
        ]);
        if (active) {
          setContract(contractResult);
          setVersions(versionsResult);
          // The backend already filters versions by contract_id, so versionsResult only contains
          // versions belonging to the requested contract. A version from another contract will not
          // appear in this list, and we correctly show an error.
          const matched = versionsResult.find((v) => v.id === versionId);
          if (matched) {
            setVersion(matched);
            setPageError(null);
          } else if (versionsResult.length > 0) {
            // Requested version not found for this contract - don't silently fall back
            const available = versionsResult.map((v) => v.version_number).join(", ");
            setVersion(null);
            setPageError(
              `Version ${versionId} not found for contract ${contractId}. Available versions: ${available || "none"}.`
            );
          } else {
            setVersion(null);
            setPageError("This contract has no versions.");
          }
        }
      } catch (error: unknown) {
        if (active && !controller.signal.aborted) {
          setPageError(errorMessage(error));
        }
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
    const currentVersion = version;
    if (!currentVersion) return;
    const versionId = currentVersion.id;
    const controller = new AbortController();
    let active = true;
    async function loadStatus() {
      try {
        const result = await getContractVersionRiskAssessments(
          contractId,
          versionId,
          controller.signal,
        );
        if (active) {
          setStatus(result);
          setAnalysisError(result.latest_attempt_status === "failed" ? result.latest_attempt_failure_detail ?? null : null);
          if (result.current_assessment_id) {
            setSelectedAssessmentId(result.current_assessment_id);
          }
        }
      } catch (error: unknown) {
        if (active && !controller.signal.aborted) {
          setAnalysisError(errorMessage(error));
        }
      }
    }
    void loadStatus();
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, version, reloadKey]);

  useEffect(() => {
    const currentVersion = version;
    const assessmentId = selectedAssessmentId;
    if (!assessmentId || !currentVersion) return;
    const versionId = currentVersion.id;
    const controller = new AbortController();
    let active = true;
    async function loadFindings() {
      try {
        setLoadingFindings(true);
        setFindingsError(null);
        const result = await getContractVersionRiskFindings(
          contractId,
          versionId,
          assessmentId!,
          controller.signal,
        );
        if (active) setFindings(result);
      } catch (error: unknown) {
        if (active) setFindingsError(errorMessage(error));
      } finally {
        if (active) setLoadingFindings(false);
      }
    }
    void loadFindings();
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, version, selectedAssessmentId]);

  useEffect(() => {
    const currentVersion = version;
    const assessmentId = selectedAssessmentId;
    const findingId = selectedFindingId;
    if (!findingId || !assessmentId || !currentVersion) return;
    const versionId = currentVersion.id;
    const controller = new AbortController();
    let active = true;
    async function loadReviews() {
      try {
        setLoadingReviews(true);
        setReviewError(null);
        const result = await getContractVersionRiskFindingReviews(
          contractId,
          versionId,
          assessmentId!,
          findingId!,
          controller.signal,
        );
        if (active) setReviews(result);
      } catch (error: unknown) {
        if (active) setReviewError(errorMessage(error));
      } finally {
        if (active) setLoadingReviews(false);
      }
    }
    void loadReviews();
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, version, selectedAssessmentId, selectedFindingId]);

  const selectedFinding = findings.find((f) => f.id === selectedFindingId) ?? null;
  const isCurrentAssessment = status?.current_assessment_id === selectedAssessmentId;
  const current = status?.assessment_history.find((a) => a.id === selectedAssessmentId) ?? null;

  async function runAssessment() {
    if (!version || running) return;
    setRunning(true);
    setAnalysisError(null);
    try {
      const result = await runContractVersionRiskAssessment(
        contractId,
        versionId,
        status?.latest_attempt_status === "failed",
      );
      setStatus(result);
      setSelectedAssessmentId(result.current_assessment_id ?? null);
      setAnalysisError(result.latest_attempt_status === "failed" ? result.latest_attempt_failure_detail ?? null : null);
    } catch (error: unknown) {
      setAnalysisError(errorMessage(error));
      try {
        setStatus(await getContractVersionRiskAssessments(contractId, versionId));
      } catch {
        // Preserve initiating error
      }
    } finally {
      setRunning(false);
    }
  }

  async function handleRerun() {
    if (!version || running) return;
    setRunning(true);
    setAnalysisError(null);
    try {
      const result = await runContractVersionRiskAssessment(contractId, versionId, true);
      setStatus(result);
      setSelectedAssessmentId(result.current_assessment_id ?? null);
      setAnalysisError(result.latest_attempt_status === "failed" ? result.latest_attempt_failure_detail ?? null : null);
    } catch (error: unknown) {
      setAnalysisError(errorMessage(error));
      try {
        setStatus(await getContractVersionRiskAssessments(contractId, versionId));
      } catch {
        // Preserve initiating error
      }
    } finally {
      setRunning(false);
    }
  }

  async function saveReview(input: ContractRiskReviewInput) {
    if (!selectedFinding || !isCurrentAssessment || saving) return;
    setSaving(true);
    setReviewError(null);
    try {
      const result = await saveContractRiskFindingReview(
        contractId,
        versionId,
        selectedAssessmentId!,
        selectedFinding.id,
        input,
      );
      setReviews(result);
    } catch (error: unknown) {
      setReviewError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  async function loadAgain() {
    setReloadKey((value) => value + 1);
  }

  async function retryFindings() {
    if (!selectedAssessmentId || !version) return;
    setFindingsError(null);
    setLoadingFindings(true);
    try {
      const result = await getContractVersionRiskFindings(
        contractId,
        version.id,
        selectedAssessmentId,
      );
      setFindings(result);
    } catch (error: unknown) {
      setFindingsError(errorMessage(error));
    } finally {
      setLoadingFindings(false);
    }
  }

  const visibleCategories = useMemo(() => {
    const set = new Set<string>();
    for (const f of findings) set.add(f.category);
    return Array.from(set).sort();
  }, [findings]);

  const matchedFindingIds = useMemo(() => {
    const matching = new Set<number>();
    const search = filters.search.trim().toLowerCase();
    for (const finding of findings) {
      const searchableText = [
        finding.clause_number,
        finding.clause_heading,
        finding.clause_text,
        finding.rule_id,
        finding.explanation,
        categoryLabels[finding.category],
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      const searchMatch = search.length === 0 || searchableText.includes(search);
      const categoryMatch = filters.category === "all" || finding.category === filters.category;
      const severityMatch = filters.severity === "all" || finding.provisional_severity === filters.severity;
      const confidenceMatch = filters.confidence === "all" || finding.confidence === filters.confidence;
      const reviewStatus = finding.latest_review?.decision ?? "none";
      const reviewMatch = filters.review === "all" || reviewStatus === filters.review;
      if (searchMatch && categoryMatch && severityMatch && confidenceMatch && reviewMatch) {
        matching.add(finding.id);
      }
    }
    return matching;
  }, [findings, filters]);

  const sortedFindings = useMemo(() => {
    return [...findings].sort((a, b) => {
      const sa = severityOrder[a.provisional_severity];
      const sb = severityOrder[b.provisional_severity];
      if (sa !== sb) return sa - sb;
      const ca = confidenceOrder[a.confidence];
      const cb = confidenceOrder[b.confidence];
      if (ca !== cb) return ca - cb;
      return a.id - b.id;
    });
  }, [findings]);

  const windowedFindings = useMemo(() => {
    const visible = sortedFindings.filter((f) => matchedFindingIds.has(f.id));
    return visible;
  }, [sortedFindings, matchedFindingIds]);

  if (loading) {
    return <div role="status" className="py-16 text-center text-sm text-slate-600">Loading Risk Intelligence workspace…</div>;
  }
  if (!validIds || pageError || !contract || !version) {
    return (
      <section role="alert" className="rounded-xl border border-rose-200 bg-white p-6">
        <h1 className="text-xl font-semibold text-slate-950">Risk workspace unavailable</h1>
        <p className="mt-2 text-sm text-rose-800">{pageError ?? "The selected contract version could not be loaded."}</p>
        <button type="button" onClick={() => void loadAgain()} className="mt-4 rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold">Try again</button>
      </section>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Link href={`/contracts/${contractId}`} className="text-sm font-medium text-slate-600 underline underline-offset-4">Back to contract</Link>
          <p className="mt-5 text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Risk Intelligence</p>
          <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">{contract.title}</h1>
          <p className="mt-2 text-sm text-slate-600">Version {version.version_number} · {version.original_filename}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href={`/contracts/${contractId}/versions/${versionId}/understanding`} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50">Document Understanding</Link>
          <Link href={`/contracts/${contractId}/versions/${versionId}/clauses`} className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-sm font-medium text-indigo-900 hover:bg-indigo-100">Clause Intelligence</Link>
          <label className="sr-only" htmlFor="risk-version">Select contract version</label>
          <select id="risk-version" aria-label="Select contract version" value={version.id} onChange={(event) => router.push(`/contracts/${contractId}/versions/${event.target.value}/risk`)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
            {versions.map((item) => <option key={item.id} value={item.id}>Version {item.version_number} · {item.original_filename}</option>)}
          </select>
        </div>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="risk-status-heading">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 id="risk-status-heading" className="font-semibold text-slate-950">Assessment lifecycle</h2>
            <p className="mt-1 text-sm text-slate-600">Latest attempt: <StatusBadge value={status?.latest_attempt_status ?? (version.processing_status === "completed" ? "pending" : version.processing_status)} /></p>
          </div>
          {version.processing_status === "completed" && !running && (!status?.current_assessment_id || status.latest_attempt_status === "failed") && (
            <button type="button" onClick={() => void runAssessment()} className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700">{status?.latest_attempt_status === "failed" ? "Retry assessment" : "Run risk assessment"}</button>
          )}
          {version.processing_status === "completed" && status?.current_assessment_id && !running && (
            <button type="button" onClick={() => void handleRerun()} className="rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Rerun assessment</button>
          )}
          {running && <StatusBadge value="processing" />}
        </div>
        {status?.current_assessment_id && (
          <p className="mt-3 text-sm text-emerald-800">Current assessment #{status.current_assessment_id} uses analysis #{status.current_analysis_id} and extraction #{status.source_extraction_id}.</p>
        )}
        {analysisError && <p role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{analysisError}</p>}
        {version.processing_status !== "completed" && <p className="mt-3 text-sm text-slate-600">Complete document extraction before running risk assessment.</p>}
        {status && status.assessment_history.length > 0 && (
          <label className="mt-4 block max-w-lg">
            <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-500">Assessment history</span>
            <select aria-label="Select risk assessment" value={selectedAssessmentId ?? ""} onChange={(event) => { setSelectedAssessmentId(Number(event.target.value)); setSelectedFindingId(null); }} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
              {status.assessment_history.map((item) => <option key={item.id} value={item.id}>Assessment #{item.id} · {item.status} · analysis #{item.clause_analysis_id}{status.current_assessment_id === item.id ? " · current" : ""}{item.is_current ? " · derived-current" : ""}</option>)}
            </select>
          </label>
        )}
      </section>

      {selectedAssessmentId ? (
        <>
          {!isCurrentAssessment && current && <div role="note" className="rounded-lg border border-slate-300 bg-slate-100 px-4 py-3 text-sm text-slate-700">This is a historical or superseded assessment. It is read-only.</div>}
          <section className="grid gap-5 xl:grid-cols-[minmax(380px,0.9fr)_minmax(0,1.1fr)]">
            <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
              <div className="border-b border-slate-100 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-semibold text-slate-950">Findings</h2>
                  <span className="text-xs text-slate-500">{findings.length} total · {windowedFindings.length} matching</span>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                  <label className="text-xs font-medium text-slate-600">Search
                    <input aria-label="Search findings" type="search" value={filters.search} onChange={(event) => setFilters((value) => ({ ...value, search: event.target.value }))} placeholder="Clause, rule, explanation…" className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs" />
                  </label>
                  <label className="text-xs font-medium text-slate-600">Category
                    <select aria-label="Filter by category" value={filters.category} onChange={(event) => setFilters((value) => ({ ...value, category: event.target.value }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All categories</option>{visibleCategories.map((cat) => <option key={cat} value={cat}>{categoryLabels[cat as RiskTaxonomyCategory]}</option>)}
                    </select>
                  </label>
                  <label className="text-xs font-medium text-slate-600">Severity
                    <select aria-label="Filter by severity" value={filters.severity} onChange={(event) => setFilters((value) => ({ ...value, severity: event.target.value }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All severities</option><option value="critical">Critical</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option><option value="unknown">Unknown</option>
                    </select>
                  </label>
                  <label className="text-xs font-medium text-slate-600">Confidence
                    <select aria-label="Filter by confidence" value={filters.confidence} onChange={(event) => setFilters((value) => ({ ...value, confidence: event.target.value }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All confidence</option><option value="strong">Strong</option><option value="moderate">Moderate</option>
                    </select>
                  </label>
                  <label className="text-xs font-medium text-slate-600">Review
                    <select aria-label="Filter by review status" value={filters.review} onChange={(event) => setFilters((value) => ({ ...value, review: event.target.value }))} className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs">
                      <option value="all">All review states</option><option value="none">Not reviewed</option><option value="confirmed">Confirmed</option><option value="dismissed">Dismissed</option><option value="needs_more_context">Needs more context</option>
                    </select>
                  </label>
                </div>
              </div>
              {loadingFindings ? <p className="p-6 text-center text-sm text-slate-600">Loading findings…</p> : findingsError ? (
                <div role="alert" className="p-6 text-center space-y-3">
                  <p className="text-sm text-rose-800">{findingsError}</p>
                  <button type="button" onClick={() => void retryFindings()} className="mx-auto rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                    Retry
                  </button>
                </div>
              ) : findings.length === 0 ? <p className="p-6 text-sm text-slate-600">This assessment has no findings.</p> : (
                <div role="list" aria-label="Risk findings" className="h-[560px] overflow-y-auto p-2">
                  {windowedFindings.length === 0 ? <p className="p-4 text-sm text-slate-600">No findings match these filters.</p> : (
                    <>
                      {windowedFindings.map((finding) => {
                        const isSelected = selectedFindingId === finding.id;
                        return (
                          <button key={finding.id} type="button" onClick={() => setSelectedFindingId(finding.id)} role="listitem" aria-selected={isSelected} className={`w-full flex h-[88px] items-stretch gap-1 rounded-lg ${isSelected ? "bg-slate-100" : "hover:bg-slate-50"} text-left`}>
                            <div className="flex shrink-0 w-20 items-center justify-center border-r border-slate-100">
                              {severityBadge(finding.provisional_severity)}
                            </div>
                            <div className="min-w-0 flex-1 overflow-hidden py-2 pr-2">
                              <span className="block truncate text-sm font-semibold text-slate-900">{finding.clause_number ? `${finding.clause_number} ` : ""}{finding.clause_heading ?? "Untitled clause"}</span>
                              <span className="mt-1 block truncate text-xs leading-5 text-slate-600">{finding.rule_id} · {categoryLabels[finding.category]}</span>
                              <span className="mt-1 flex flex-wrap gap-1.5">{confidenceBadge(finding.confidence)}{finding.latest_review && reviewDecisionBadge(finding.latest_review.decision)}</span>
                            </div>
                            <div className="flex shrink-0 w-24 items-center justify-center border-l border-slate-100 px-1">
                              <span className="text-xs text-slate-500">{finding.evidence.length} evidence</span>
                            </div>
                          </button>
                        );
                      })}
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-5">
              <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="finding-detail-heading">
                <h2 id="finding-detail-heading" className="font-semibold text-slate-950">Finding detail</h2>
                {!selectedFinding ? <p className="mt-3 text-sm text-slate-600">Select a finding to inspect its evidence and provenance.</p> : (
                  <>
                    <div className="mt-3 flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Rule {selectedFinding.rule_id} v{selectedFinding.rule_version} · {categoryLabels[selectedFinding.category]}</p>
                        <h3 className="mt-1 text-lg font-semibold text-slate-950">{selectedFinding.clause_number ? `${selectedFinding.clause_number} ` : ""}{selectedFinding.clause_heading ?? "Untitled clause"}</h3>
                      </div>
                      <div className="flex items-center gap-2">
                        {severityBadge(selectedFinding.provisional_severity)}
                        {confidenceBadge(selectedFinding.confidence)}
                      </div>
                    </div>
                    <div className="mt-4 grid gap-3 sm:grid-cols-2">
                      <Metric label="Rule ID" value={`${selectedFinding.rule_id} v${selectedFinding.rule_version}`} />
                      <Metric label="Category" value={categoryLabels[selectedFinding.category]} />
                      <Metric label="Provisional severity (review priority)" value={selectedFinding.provisional_severity} />
                      <Metric label="Confidence (match strength)" value={selectedFinding.confidence} />
                    </div>
                    <div className="mt-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Explanation</p><p className="mt-1 whitespace-pre-wrap break-words text-sm leading-5 text-slate-700">{selectedFinding.explanation}</p></div>
                    <div className="mt-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Matched conditions</p><p className="mt-1 text-sm text-slate-700">{selectedFinding.matched_conditions.length ? selectedFinding.matched_conditions.join(", ") : "None"}</p></div>
                    {selectedFinding.uncertainty_codes.length > 0 && <div className="mt-4 rounded-lg bg-amber-50 p-3"><p className="text-xs font-semibold uppercase tracking-wide text-amber-900">Uncertainty codes</p><p className="mt-1 text-sm text-amber-950">{selectedFinding.uncertainty_codes.join(", ")}</p></div>}
                    <div className="mt-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Fingerprint</p><p className="mt-1 font-mono text-xs text-slate-600">{selectedFinding.fingerprint}</p></div>
                    <div className="mt-4 rounded-lg bg-slate-50 p-4"><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Clause text (automated)</p><pre className="mt-2 whitespace-pre-wrap break-words font-sans text-sm leading-6 text-slate-800">{selectedFinding.clause_text}</pre></div>
                    <div className="mt-4"><h3 className="text-sm font-semibold text-slate-900">Source evidence ({selectedFinding.evidence.length})</h3>{selectedFinding.evidence.length === 0 ? <p className="mt-2 text-sm text-slate-600">No evidence fragments for this finding.</p> : <ol className="mt-2 space-y-2">{selectedFinding.evidence.map((ev) => <li key={ev.id} className="rounded-lg border border-slate-200 p-3 text-sm"><div className="flex flex-wrap items-center justify-between gap-2"><div className="flex items-center gap-2"><span className="font-medium text-slate-900">Block {ev.source_block_index + 1}{ev.page_number !== null ? ` · Page ${ev.page_number}` : ""}</span>{ev.source_clause_id ? <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">Cross-clause: {ev.source_clause_number ?? ev.source_clause_id}</span> : null}</div><span className="text-xs text-slate-500">Condition: {ev.condition_code}</span></div><p className="mt-1 text-xs text-slate-600">Offsets [{ev.start_char}, {ev.end_char}) · zero-based Unicode code points</p><p className="mt-2 whitespace-pre-wrap break-words font-mono text-xs leading-5 text-slate-700 bg-white rounded p-2">{ev.excerpt}</p></li>)}</ol>}</div>
                    {reviews?.history?.length ? <div className="mt-5 border-t border-slate-100 pt-4"><h3 className="text-sm font-semibold text-slate-900">Review history</h3><ol className="mt-2 space-y-2">{[...reviews.history].reverse().map((event) => <li key={event.id} className="rounded-lg bg-slate-50 p-3 text-xs"><p className="font-medium text-slate-800">{event.decision.replaceAll("_", " ")} · {formatDate(event.created_at)}</p>{event.annotation && <p className="mt-1 text-slate-600">{event.annotation}</p>}</li>)}</ol></div> : null}
                  </>
                )}
              </section>

              {selectedFinding && (
                <ReviewEditor
                  key={`${selectedFinding.id}-${reviews?.history.length ?? 0}`}
                  finding={selectedFinding}
                  reviews={reviews}
                  enabled={isCurrentAssessment}
                  loading={loadingReviews}
                  saving={saving}
                  error={reviewError}
                  onSave={saveReview}
                />
              )}
            </div>
          </section>
        </>
      ) : (
        <section className="rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
          <h2 className="text-lg font-semibold text-slate-950">No risk assessment for this version</h2>
          <p className="mx-auto mt-2 max-w-xl text-sm text-slate-600">Run extraction in Document Understanding, then clause analysis, then start a risk assessment to generate findings.</p>
          <div className="mt-4 flex justify-center gap-3">
            <Link href={`/contracts/${contractId}/versions/${versionId}/understanding`} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium">Open Document Understanding</Link>
            <Link href={`/contracts/${contractId}/versions/${versionId}/clauses`} className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-sm font-medium text-indigo-900">Open Clause Intelligence</Link>
          </div>
        </section>
      )}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return <div className="rounded-lg bg-slate-50 p-3"><p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p><p className="mt-1 text-sm font-medium capitalize text-slate-900">{value}</p></div>;
}

function ReviewEditor({
  finding,
  reviews,
  enabled,
  loading,
  saving,
  error,
  onSave,
}: {
  finding: ContractRiskFindingRead;
  reviews: ContractRiskFindingReviewsRead | null;
  enabled: boolean;
  loading: boolean;
  saving: boolean;
  error: string | null;
  onSave: (input: ContractRiskReviewInput) => Promise<void>;
}) {
  const [decision, setDecision] = useState<RiskReviewDecision>(reviews?.latest_decision ?? "needs_more_context");
  const [annotation, setAnnotation] = useState<string>(reviews?.latest_annotation ?? "");

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm" aria-labelledby="lawyer-review-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="lawyer-review-heading" className="font-semibold text-slate-950">Lawyer review</h2>
          <p className="mt-1 text-xs text-slate-500">Decisions are append-only. Historical assessments are read-only.</p>
        </div>
        {enabled && reviews?.latest_decision && reviewDecisionBadge(reviews.latest_decision)}
      </div>
      {loading ? <p role="status" className="mt-4 text-sm text-slate-600">Loading review history…</p> : error ? <p role="alert" className="mt-4 text-sm text-rose-800">{error}</p> : null}
      {!enabled && <p role="note" className="mt-4 rounded-lg bg-slate-100 p-3 text-sm text-slate-700">Historical assessment is read-only.</p>}
      <form className="mt-4 space-y-3" onSubmit={(event) => { event.preventDefault(); void onSave({ decision, annotation: annotation.trim() || null }); }}>
        <fieldset disabled={!enabled || loading || saving} className="space-y-3 disabled:opacity-60">
          <label className="block text-xs font-semibold text-slate-700">Decision
            <select aria-label="Set review decision" value={decision} onChange={(event) => setDecision(event.target.value as RiskReviewDecision)} className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
              <option value="confirmed">Confirmed</option>
              <option value="dismissed">Dismissed</option>
              <option value="needs_more_context">Needs more context</option>
            </select>
          </label>
          <label className="block text-xs font-semibold text-slate-700">Annotation (optional, max 5,000 characters)
            <textarea value={annotation} onChange={(event) => setAnnotation(event.target.value)} maxLength={5000} rows={3} className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm leading-5" />
            <p className="mt-1 text-[11px] text-slate-500">{annotation.length}/5000</p>
          </label>
        </fieldset>
        {error && <p role="alert" className="text-sm text-rose-800">Save failed: {error}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-slate-500">Reviewer identity is not captured by this application.</p>
          <button type="submit" disabled={!enabled || loading || saving} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{saving ? "Saving review…" : "Save review"}</button>
        </div>
      </form>
    </section>
  );
}
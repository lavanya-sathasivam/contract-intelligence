"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api/client";
import {
  assessContractVersionQuality,
  getContract,
  getContractVersionExtraction,
  getContractVersionNormalization,
  getContractVersionQuality,
  getContractVersionStructure,
  getContractVersions,
  normalizeContractVersion,
  processContractVersion,
  recognizeContractVersionStructure,
} from "@/lib/api/contracts";
import type {
  ContractRead,
  ContractVersionExtractionRead,
  ContractVersionNormalizationRead,
  ContractVersionQualityAssessmentRead,
  ContractVersionRead,
  ContractVersionStructureRead,
} from "@/lib/api/types";

type Stage = "extraction" | "structure" | "normalization" | "quality";
type TextView = "original" | "normalized";
type StageErrors = Record<Stage, string | null>;

const noStageErrors = (): StageErrors => ({
  extraction: null,
  structure: null,
  normalization: null,
  quality: null,
});

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The request could not be completed.";
}

function formatUploadedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function statusStyle(status: string): string {
  if (status === "completed" || status === "clear") {
    return "bg-emerald-100 text-emerald-800";
  }
  if (status === "failed" || status === "insufficient") {
    return "bg-rose-100 text-rose-800";
  }
  if (status === "warnings") return "bg-amber-100 text-amber-900";
  if (status === "processing") return "bg-sky-100 text-sky-800";
  return "bg-slate-100 text-slate-700";
}

function StatusPill({ status }: { status: string }) {
  return (
    <span
      className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${statusStyle(status)}`}
    >
      {status}
    </span>
  );
}

function stageError(
  result: PromiseSettledResult<unknown>,
): string | null {
  return result.status === "rejected" ? messageFrom(result.reason) : null;
}

export function DocumentUnderstandingWorkspace({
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
  const [extraction, setExtraction] =
    useState<ContractVersionExtractionRead | null>(null);
  const [structure, setStructure] =
    useState<ContractVersionStructureRead | null>(null);
  const [normalization, setNormalization] =
    useState<ContractVersionNormalizationRead | null>(null);
  const [quality, setQuality] =
    useState<ContractVersionQualityAssessmentRead | null>(null);
  const [stageErrors, setStageErrors] = useState<StageErrors>(noStageErrors);
  const [pageError, setPageError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [runningStage, setRunningStage] = useState<Stage | null>(null);
  const [textView, setTextView] = useState<TextView>("original");
  const [reloadKey, setReloadKey] = useState(0);
  const actionInProgress = useRef(false);
  const validIds =
    Number.isSafeInteger(contractId) &&
    contractId > 0 &&
    Number.isSafeInteger(versionId) &&
    versionId > 0;

  function reloadWorkspace() {
    setLoading(true);
    setPageError(null);
    setExtraction(null);
    setStructure(null);
    setNormalization(null);
    setQuality(null);
    setStageErrors(noStageErrors());
    setReloadKey((key) => key + 1);
  }

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    if (!validIds) {
      return () => {
        active = false;
        controller.abort();
      };
    }

    async function loadWorkspace() {
      try {
        const [loadedContract, loadedVersions] = await Promise.all([
          getContract(contractId, controller.signal),
          getContractVersions(contractId, controller.signal),
        ]);
        if (!active) return;
        const selectedVersion =
          loadedVersions.find((item) => item.id === versionId) ?? null;
        if (!selectedVersion) {
          setPageError("This version does not belong to the requested contract.");
          return;
        }
        setContract(loadedContract);
        setVersions(
          [...loadedVersions].sort(
            (first, second) => first.version_number - second.version_number,
          ),
        );
        setVersion(selectedVersion);

        if (selectedVersion.processing_status !== "completed") return;

        const extractionResult = await getContractVersionExtraction(
          contractId,
          versionId,
          controller.signal,
        ).then(
          (data) => ({ data, error: null }),
          (error: unknown) => ({ data: null, error: messageFrom(error) }),
        );
        if (!active) return;
        if (!extractionResult.data) {
          setStageErrors((current) => ({
            ...current,
            extraction: extractionResult.error,
          }));
          return;
        }
        setExtraction(extractionResult.data);

        const [structureResult, normalizationResult, qualityResult] =
          await Promise.allSettled([
            getContractVersionStructure(
              contractId,
              versionId,
              controller.signal,
            ),
            getContractVersionNormalization(
              contractId,
              versionId,
              controller.signal,
            ),
            getContractVersionQuality(
              contractId,
              versionId,
              controller.signal,
            ),
          ]);
        if (!active) return;
        if (structureResult.status === "fulfilled") {
          setStructure(structureResult.value);
        }
        if (normalizationResult.status === "fulfilled") {
          setNormalization(normalizationResult.value);
        }
        if (qualityResult.status === "fulfilled") {
          setQuality(qualityResult.value);
        }
        setStageErrors({
          extraction: null,
          structure: stageError(structureResult),
          normalization: stageError(normalizationResult),
          quality: stageError(qualityResult),
        });
      } catch (error: unknown) {
        if (active && !controller.signal.aborted) {
          setPageError(messageFrom(error));
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadWorkspace();
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, versionId, validIds, reloadKey]);

  async function runStage(stage: Stage) {
    if (!version || actionInProgress.current) return;
    actionInProgress.current = true;
    setRunningStage(stage);
    setStageErrors((current) => ({ ...current, [stage]: null }));
    try {
      if (stage === "extraction") {
        await processContractVersion(contractId, version.id);
        reloadWorkspace();
        return;
      }
      if (stage === "structure") {
        setStructure(
          await recognizeContractVersionStructure(contractId, version.id),
        );
      } else if (stage === "normalization") {
        setNormalization(
          await normalizeContractVersion(contractId, version.id),
        );
      } else {
        setQuality(await assessContractVersionQuality(contractId, version.id));
      }
    } catch (error: unknown) {
      let actionError = messageFrom(error);
      if (stage === "extraction") {
        try {
          const refreshedVersions = await getContractVersions(contractId);
          const refreshedVersion =
            refreshedVersions.find((item) => item.id === version.id) ?? null;
          if (refreshedVersion) {
            setVersion(refreshedVersion);
            setVersions(
              [...refreshedVersions].sort(
                (first, second) =>
                  first.version_number - second.version_number,
              ),
            );
          }
        } catch (refreshError: unknown) {
          actionError += ` Processing status could not be refreshed: ${messageFrom(refreshError)}`;
        }
      }
      setStageErrors((current) => ({
        ...current,
        [stage]: actionError,
      }));
    } finally {
      actionInProgress.current = false;
      setRunningStage(null);
    }
  }

  if (!validIds) {
    return (
      <section role="alert" className="rounded-xl border border-rose-200 bg-white p-6">
        <h1 className="text-xl font-semibold text-slate-950">
          Document workspace unavailable
        </h1>
        <p className="mt-2 text-sm text-rose-800">
          The contract or version ID is invalid.
        </p>
      </section>
    );
  }

  if (loading) {
    return (
      <div role="status" className="py-16 text-center text-sm text-slate-600">
        Loading document understanding workspace…
      </div>
    );
  }

  if (pageError || !contract || !version) {
    return (
      <section role="alert" className="rounded-xl border border-rose-200 bg-white p-6">
        <h1 className="text-xl font-semibold text-slate-950">
          Document workspace unavailable
        </h1>
        <p className="mt-2 text-sm text-rose-800">
          {pageError ?? "The selected contract version could not be loaded."}
        </p>
        <button
          type="button"
          onClick={reloadWorkspace}
          className="mt-4 rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
        >
          Try again
        </button>
        <Link
          href={`/contracts/${contractId}`}
          className="mt-5 inline-block text-sm font-semibold text-slate-800 underline underline-offset-4"
        >
          Return to contract details
        </Link>
      </section>
    );
  }

  const extractionAvailable =
    version.processing_status === "completed" && extraction !== null;
  const stageStatus = (stage: Stage): string => {
    if (runningStage === stage) return "processing";
    if (stageErrors[stage]?.toLowerCase().includes("in progress")) {
      return "processing";
    }
    if (stageErrors[stage]) return "failed";
    if (stage === "extraction") return version.processing_status;
    if (stage === "structure") return structure?.status ?? "pending";
    if (stage === "normalization") return normalization?.status ?? "pending";
    return quality?.status ?? "pending";
  };
  const canRun = (stage: Stage): boolean => {
    if (runningStage !== null) return false;
    if (stage === "extraction") {
      return (
        version.processing_status === "pending" ||
        version.processing_status === "failed"
      );
    }
    if (!extractionAvailable) return false;
    if (stage === "structure") {
      return (
        (stageStatus(stage) === "failed" ||
          structure?.status !== "completed") &&
        stageStatus(stage) !== "processing"
      );
    }
    if (stage === "normalization") {
      return (
        (stageStatus(stage) === "failed" ||
          normalization?.status !== "completed") &&
        stageStatus(stage) !== "processing"
      );
    }
    return (
      normalization?.status === "completed" &&
      (stageStatus(stage) === "failed" || quality?.status !== "completed") &&
      stageStatus(stage) !== "processing"
    );
  };
  const structureElements = [...(structure?.elements ?? [])].sort(
    (first, second) =>
      first.block_order - second.block_order ||
      first.element_order - second.element_order,
  );
  const originalBlocks = extraction?.blocks ?? [];
  const normalizedBlocks = normalization?.blocks ?? [];
  const qualityStageStatus = stageStatus("quality");
  const qualityPanelStatus =
    qualityStageStatus === "failed" || qualityStageStatus === "processing"
      ? qualityStageStatus
      : quality?.quality_level ?? qualityStageStatus;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            href={`/contracts/${contractId}`}
            className="text-sm font-medium text-slate-600 underline decoration-slate-300 underline-offset-4 hover:text-slate-900"
          >
            Back to contract details
          </Link>
          <Link
            href={`/contracts/${contractId}/versions/${versionId}/clauses`}
            className="ml-4 text-sm font-medium text-indigo-700 underline decoration-indigo-300 underline-offset-4 hover:text-indigo-900"
          >
            Clause Intelligence
          </Link>
          <p className="mt-5 text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
            Document understanding
          </p>
          <h1 className="mt-2 break-words text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
            {contract.title}
          </h1>
          <p className="mt-2 text-sm text-slate-600">
            Version {version.version_number} · {version.original_filename}
          </p>
        </div>
        <label className="min-w-56">
          <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
            Selected version
          </span>
          <select
            aria-label="Select contract version"
            value={version.id}
            disabled={runningStage !== null}
            onChange={(event) => {
              const nextVersionId = Number(event.target.value);
              router.push(
                `/contracts/${contractId}/versions/${nextVersionId}/understanding`,
              );
            }}
            className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900"
          >
            {versions.map((item) => (
              <option key={item.id} value={item.id}>
                Version {item.version_number} · {item.original_filename}
              </option>
            ))}
          </select>
        </label>
      </div>

      <section
        aria-labelledby="document-overview-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2
            id="document-overview-heading"
            className="text-base font-semibold text-slate-950"
          >
            Version overview
          </h2>
          <StatusPill status={version.processing_status} />
        </div>
        <dl className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <OverviewItem label="Contract" value={contract.title} />
          <OverviewItem
            label="Version"
            value={`Version ${version.version_number}`}
          />
          <OverviewItem label="Filename" value={version.original_filename} />
          <OverviewItem
            label="Uploaded"
            value={formatUploadedAt(version.uploaded_at)}
          />
        </dl>
        {version.processing_error && (
          <p role="alert" className="mt-4 text-sm text-rose-800">
            {version.processing_error}
          </p>
        )}
      </section>

      <section
        aria-labelledby="processing-workflow-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <h2
          id="processing-workflow-heading"
          className="text-base font-semibold text-slate-950"
        >
          Processing workflow
        </h2>
        <p className="mt-1 text-sm text-slate-600">
          Each result is saved for this exact version. Structure recognition is
          optional; normalization can use extraction blocks directly.
        </p>
        <ol className="mt-4 space-y-3">
          <WorkflowStep
            number={1}
            title="Validation and text extraction"
            status={stageStatus("extraction")}
            error={stageErrors.extraction}
            busy={runningStage === "extraction"}
            canRun={canRun("extraction")}
            actionLabel={
              stageStatus("extraction") === "failed"
                ? "Retry extraction"
                : "Validate and extract"
            }
            onRun={() => void runStage("extraction")}
          />
          <WorkflowStep
            number={2}
            title="Document structure"
            status={stageStatus("structure")}
            error={
              stageStatus("structure") === "processing"
                ? null
                : stageErrors.structure
            }
            busy={runningStage === "structure"}
            canRun={canRun("structure")}
            actionLabel={
              stageStatus("structure") === "failed"
                ? "Retry recognition"
                : "Recognize structure"
            }
            optional
            onRun={() => void runStage("structure")}
          />
          <WorkflowStep
            number={3}
            title="Text normalization"
            status={stageStatus("normalization")}
            error={
              stageStatus("normalization") === "processing"
                ? null
                : stageErrors.normalization
            }
            busy={runningStage === "normalization"}
            canRun={canRun("normalization")}
            actionLabel={
              stageStatus("normalization") === "failed"
                ? "Retry normalization"
                : "Normalize text"
            }
            onRun={() => void runStage("normalization")}
          />
          <WorkflowStep
            number={4}
            title="Extraction quality"
            status={stageStatus("quality")}
            error={
              stageStatus("quality") === "processing"
                ? null
                : stageErrors.quality
            }
            busy={runningStage === "quality"}
            canRun={canRun("quality")}
            actionLabel={
              stageStatus("quality") === "failed"
                ? "Retry assessment"
                : "Assess quality"
            }
            onRun={() => void runStage("quality")}
          />
        </ol>
      </section>

      <section
        aria-labelledby="document-text-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2
              id="document-text-heading"
              className="text-base font-semibold text-slate-950"
            >
              Document text
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Original extraction is preserved. Switch views to compare it with
              the separate normalized result.
            </p>
          </div>
          <div
            role="group"
            aria-label="Text view"
            className="inline-flex rounded-lg border border-slate-200 p-1"
          >
            <TextViewButton
              selected={textView === "original"}
              onClick={() => setTextView("original")}
            >
              Original
            </TextViewButton>
            <TextViewButton
              selected={textView === "normalized"}
              onClick={() => setTextView("normalized")}
            >
              Normalized
            </TextViewButton>
          </div>
        </div>
        {version.processing_status !== "completed" ? (
          <EmptyPanel>
            Run validation and extraction to view document text.
          </EmptyPanel>
        ) : stageErrors.extraction ? (
          <div className="mt-4">
            <p role="alert" className="text-sm text-rose-800">
              Extracted content could not be loaded: {stageErrors.extraction}
            </p>
            {version.processing_status === "completed" && (
              <button
                type="button"
                onClick={reloadWorkspace}
                className="mt-2 text-sm font-semibold text-slate-700 underline underline-offset-4"
              >
                Reload extracted results
              </button>
            )}
          </div>
        ) : textView === "original" ? (
          originalBlocks.length === 0 ? (
            <EmptyPanel>No original text blocks are available.</EmptyPanel>
          ) : (
            <div className="mt-4 space-y-3">
              {originalBlocks.map((block) => (
                <article
                  key={block.block_index}
                  className="rounded-lg border border-slate-200 bg-slate-50 p-4"
                >
                  <BlockMetadata
                    label={`Block ${block.block_index + 1}`}
                    type={block.block_type}
                    pageNumber={block.page_number}
                  />
                  <pre className="mt-3 whitespace-pre-wrap break-words font-sans text-sm leading-6 text-slate-800">
                    {block.text || "(Empty block)"}
                  </pre>
                </article>
              ))}
            </div>
          )
        ) : !normalization ||
          (normalization.status !== "completed" &&
            normalizedBlocks.length === 0) ? (
          <EmptyPanel>
            {stageStatus("normalization") === "processing"
              ? "Normalization is in progress."
              : stageErrors.normalization
              ? `Normalization failed: ${stageErrors.normalization}`
              : "Complete text normalization to view normalized content."}
          </EmptyPanel>
        ) : normalizedBlocks.length === 0 ? (
          <EmptyPanel>No normalized text blocks are available.</EmptyPanel>
        ) : (
          <>
            {normalization.status === "failed" &&
              normalizedBlocks.length > 0 && (
                <p role="status" className="mt-4 text-sm text-amber-900">
                  The latest attempt failed; showing the previous saved
                  normalized text.
                </p>
              )}
            {stageErrors.normalization && normalizedBlocks.length > 0 && (
              <p role="alert" className="mt-4 text-sm text-rose-800">
                The latest normalization attempt failed:{" "}
                {stageErrors.normalization}
              </p>
            )}
            <div className="mt-4 space-y-3">
              {normalizedBlocks.map((block) => (
                <article
                  key={`${block.source_extraction_block_id}-${block.unit_index}`}
                  className="rounded-lg border border-slate-200 bg-slate-50 p-4"
                >
                  <BlockMetadata
                    label={`Block ${block.block_order + 1}${block.unit_index ? ` · Part ${block.unit_index + 1}` : ""}`}
                    type={block.block_type}
                    pageNumber={block.page_number}
                  />
                  <p className="mt-1 text-xs text-slate-500">
                    Source extraction block #{block.source_extraction_block_id}
                  </p>
                  {block.source_structure_element_ids.length > 0 && (
                    <p className="mt-1 text-xs text-slate-500">
                      Structure element
                      {block.source_structure_element_ids.length === 1
                        ? ""
                        : "s"}{" "}
                      #{block.source_structure_element_ids.join(", #")}
                    </p>
                  )}
                  <pre className="mt-3 whitespace-pre-wrap break-words font-sans text-sm leading-6 text-slate-800">
                    {block.normalized_text || "(Empty block)"}
                  </pre>
                </article>
              ))}
            </div>
          </>
        )}
      </section>

      <section
        aria-labelledby="document-structure-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2
              id="document-structure-heading"
              className="text-base font-semibold text-slate-950"
            >
              Document structure
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Elements remain in source reading order and link to extraction
              blocks.
            </p>
          </div>
          {version.processing_status === "completed" && (
            <StatusPill status={stageStatus("structure")} />
          )}
        </div>
        {version.processing_status !== "completed" ? (
          <EmptyPanel>
            Structure recognition becomes available after text extraction.
          </EmptyPanel>
        ) : (
          <>
            {stageErrors.structure && (
              <p role="alert" className="mt-4 text-sm text-rose-800">
                The latest structure operation failed: {stageErrors.structure}
              </p>
            )}
            {structureElements.length === 0 ? (
              <EmptyPanel>
                {stageStatus("structure") === "processing"
                  ? "Structure recognition is in progress."
                  : structure?.status === "failed"
                    ? structure.error ?? "Structure recognition failed."
                    : "No recognized structure is available yet."}
              </EmptyPanel>
            ) : (
              <ol className="mt-4 space-y-2">
                {structureElements.map((element) => (
                  <li
                    key={element.id}
                    className={`rounded-lg border p-3 ${
                      element.uncertain
                        ? "border-amber-300 bg-amber-50"
                        : "border-slate-200 bg-slate-50"
                    }`}
                    style={{
                      marginInlineStart: `${Math.min(element.hierarchy_level, 5) * 1.25}rem`,
                    }}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-white px-2 py-0.5 text-xs font-medium capitalize text-slate-700">
                        {element.element_type.replaceAll("_", " ")}
                      </span>
                      {element.section_number && (
                        <span className="text-xs font-medium text-slate-600">
                          {element.section_number}
                        </span>
                      )}
                      {element.uncertain && (
                        <span className="rounded-full bg-amber-200 px-2 py-0.5 text-xs font-semibold text-amber-950">
                          Uncertain · {Math.round(element.confidence * 100)}%
                        </span>
                      )}
                      <span className="text-xs text-slate-500">
                        Source block #{element.source_block_id}
                        {element.parent_id !== null
                          ? ` · Parent element #${element.parent_id}`
                          : ""}
                        {element.page_number !== null
                          ? ` · Page ${element.page_number}`
                          : ""}
                      </span>
                    </div>
                    <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-slate-800">
                      {element.text}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </section>

      <section
        aria-labelledby="quality-panel-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2
              id="quality-panel-heading"
              className="text-base font-semibold text-slate-950"
            >
              Extraction quality
            </h2>
            {quality?.assessed_at && (
              <p className="mt-1 text-xs text-slate-500">
                Assessed {formatUploadedAt(quality.assessed_at)}
              </p>
            )}
          </div>
          <StatusPill status={qualityPanelStatus} />
        </div>
        {stageErrors.quality && !quality && (
          <p role="alert" className="mt-4 text-sm text-rose-800">
            The latest quality operation failed: {stageErrors.quality}
          </p>
        )}
        {quality?.scope_note && (
          <p className="mt-3 text-sm text-slate-600">{quality.scope_note}</p>
        )}
        {quality?.error && (
          <p className="mt-3 text-sm text-rose-800">{quality.error}</p>
        )}
        {quality?.status === "failed" && quality.quality_level && (
          <p role="status" className="mt-3 text-sm text-amber-900">
            The latest assessment failed; the previous saved result is retained.
          </p>
        )}
        {stageErrors.quality && quality?.quality_level && (
          <p role="alert" className="mt-3 text-sm text-rose-800">
            The latest quality operation failed: {stageErrors.quality}
          </p>
        )}
        {!quality || quality.quality_level === null ? (
          <EmptyPanel>
            {stageStatus("quality") === "processing"
              ? "Quality assessment is in progress."
              : quality?.status === "failed"
                ? quality.error ?? "Quality assessment failed."
                : "Complete normalization, then assess extraction quality."}
          </EmptyPanel>
        ) : quality.warnings.length === 0 ? (
          <EmptyPanel>No extraction quality warnings were reported.</EmptyPanel>
        ) : (
          <ul className="mt-4 space-y-3">
            {quality.warnings.map((warning) => (
              <li
                key={warning.id}
                className="rounded-lg border border-amber-200 bg-amber-50 p-4"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold uppercase tracking-wide text-amber-950">
                    {warning.code.replaceAll("_", " ")}
                  </span>
                  <span className="rounded-full bg-white px-2 py-0.5 text-xs font-medium capitalize text-amber-900">
                    {warning.severity}
                  </span>
                  {warning.page_number !== null && (
                    <span className="text-xs text-amber-900">
                      Page {warning.page_number}
                    </span>
                  )}
                  {warning.source_extraction_block_id !== null && (
                    <span className="text-xs text-amber-900">
                      Block #{warning.source_extraction_block_id}
                    </span>
                  )}
                </div>
                <p className="mt-2 text-sm leading-6 text-amber-950">
                  {warning.explanation}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function OverviewItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="mt-1 break-words text-sm text-slate-900">{value}</dd>
    </div>
  );
}

function WorkflowStep({
  number,
  title,
  status,
  error,
  busy,
  canRun,
  actionLabel,
  optional = false,
  onRun,
}: {
  number: number;
  title: string;
  status: string;
  error: string | null;
  busy: boolean;
  canRun: boolean;
  actionLabel: string;
  optional?: boolean;
  onRun: () => void;
}) {
  return (
    <li className="rounded-lg border border-slate-200 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-100 text-sm font-semibold text-slate-700">
            {number}
          </span>
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              {title}
              {optional && (
                <span className="ml-2 text-xs font-normal text-slate-500">
                  Optional
                </span>
              )}
            </h3>
            {error && (
              <p role="alert" className="mt-1 text-sm text-rose-800">
                {error}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-3">
          <StatusPill status={busy ? "processing" : status} />
          {canRun && (
            <button
              type="button"
              disabled={busy}
              onClick={onRun}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? "Working…" : actionLabel}
            </button>
          )}
        </div>
      </div>
    </li>
  );
}

function TextViewButton({
  selected,
  onClick,
  children,
}: {
  selected: boolean;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className={`rounded-md px-3 py-1.5 text-sm font-medium ${
        selected
          ? "bg-slate-900 text-white"
          : "text-slate-600 hover:bg-slate-100"
      }`}
    >
      {children}
    </button>
  );
}

function BlockMetadata({
  label,
  type,
  pageNumber,
}: {
  label: string;
  type: string;
  pageNumber: number | null;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
      <span className="font-semibold text-slate-700">{label}</span>
      <span className="rounded bg-white px-2 py-0.5 capitalize">{type}</span>
      {pageNumber !== null && <span>Page {pageNumber}</span>}
    </div>
  );
}

function EmptyPanel({ children }: { children: string }) {
  return (
    <p className="mt-4 rounded-lg bg-slate-50 p-4 text-sm text-slate-600">
      {children}
    </p>
  );
}

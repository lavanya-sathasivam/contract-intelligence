"use client";

import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from "react";
import Link from "next/link";
import { ApiError } from "@/lib/api/client";
import {
  downloadContractVersion,
  downloadOriginalContract,
  getContractVersions,
  processContractVersion,
  uploadContractVersion,
} from "@/lib/api/contracts";
import type { ContractVersionRead } from "@/lib/api/types";
import {
  formatFileSize,
  validateDocumentFile,
} from "@/lib/contracts/document-file";

type ContractVersionsPanelProps = {
  contractId: number;
  onVersionCountChange: (count: number) => void;
};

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

function filenameFromContentDisposition(
  contentDisposition: string | null,
): string | null {
  if (!contentDisposition) return null;

  const encodedFilename = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(
    contentDisposition,
  )?.[1];
  if (encodedFilename) {
    const value = encodedFilename.trim().replace(/^"|"$/g, "");
    try {
      return decodeURIComponent(value);
    } catch {
      return value;
    }
  }

  const quotedFilename = /filename\s*=\s*"((?:\\.|[^"])*)"/i.exec(
    contentDisposition,
  )?.[1];
  const plainFilename =
    quotedFilename ??
    /filename\s*=\s*([^;]+)/i.exec(contentDisposition)?.[1]?.trim();
  return plainFilename?.replace(/^"|"$/g, "") || null;
}

function triggerDownload(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function versionFallbackFilename(version: ContractVersionRead): string {
  const extension =
    version.content_type === "application/pdf"
      ? ".pdf"
      : ".docx";
  return `contract-version-${version.version_number}${extension}`;
}

export function ContractVersionsPanel({
  contractId,
  onVersionCountChange,
}: ContractVersionsPanelProps) {
  const [versions, setVersions] = useState<ContractVersionRead[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(true);
  const [versionsError, setVersionsError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [downloadingTarget, setDownloadingTarget] = useState<string | null>(
    null,
  );
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadSuccess, setDownloadSuccess] = useState<string | null>(null);
  const [processingVersionId, setProcessingVersionId] = useState<number | null>(
    null,
  );
  const [processingError, setProcessingError] = useState<string | null>(null);
  const [processingSuccess, setProcessingSuccess] = useState<string | null>(null);
  const uploadInProgressRef = useRef(false);
  const downloadInProgressRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    getContractVersions(contractId, controller.signal)
      .then((result) => {
        if (active) {
          setVersions(result);
          setVersionsError(null);
        }
      })
      .catch((error: unknown) => {
        if (active && !controller.signal.aborted) {
          setVersionsError(messageFrom(error));
        }
      })
      .finally(() => {
        if (active) setVersionsLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [contractId, reloadKey]);

  async function refreshVersions() {
    setVersionsLoading(true);
    setVersionsError(null);
    try {
      setVersions(await getContractVersions(contractId));
    } catch (error: unknown) {
      setVersionsError(messageFrom(error));
    } finally {
      setVersionsLoading(false);
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0] ?? null;
    event.target.value = "";
    setSelectionError(null);
    setUploadError(null);
    setUploadSuccess(null);
    setConfirmed(false);

    if (!selected) {
      setFile(null);
      return;
    }

    const validationError = validateDocumentFile(selected);
    if (validationError) {
      setFile(null);
      setSelectionError(validationError);
      return;
    }
    setFile(selected);
  }

  async function submitVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (uploadInProgressRef.current) return;
    if (!file) {
      setSelectionError("Choose a PDF or DOCX file.");
      return;
    }
    if (!confirmed) return;

    uploadInProgressRef.current = true;
    setUploading(true);
    setUploadError(null);
    setUploadSuccess(null);
    try {
      const uploaded = await uploadContractVersion(contractId, file);
      setUploadSuccess(`Version ${uploaded.version_number} uploaded successfully.`);
      onVersionCountChange(uploaded.version_number);
      setFile(null);
      setConfirmed(false);
      await refreshVersions();
    } catch (error: unknown) {
      setUploadError(messageFrom(error));
    } finally {
      uploadInProgressRef.current = false;
      setUploading(false);
    }
  }

  async function downloadVersion(
    version: ContractVersionRead,
    isCurrent: boolean,
  ) {
    const target = isCurrent ? "current" : String(version.id);
    if (downloadInProgressRef.current) return;

    downloadInProgressRef.current = true;
    setDownloadingTarget(target);
    setDownloadError(null);
    setDownloadSuccess(null);
    try {
      const result =
        isCurrent && version.version_number === 1
          ? await downloadOriginalContract(contractId)
          : await downloadContractVersion(contractId, version.id);
      const filename =
        filenameFromContentDisposition(result.contentDisposition) ??
        version.original_filename ??
        versionFallbackFilename(version);
      triggerDownload(result.blob, filename);
      setDownloadSuccess(`Download started: ${filename}`);
    } catch (error: unknown) {
      const label = isCurrent
        ? "The current contract document"
        : `Version ${version.version_number}`;
      setDownloadError(`${label} could not be downloaded: ${messageFrom(error)}`);
    } finally {
      downloadInProgressRef.current = false;
      setDownloadingTarget(null);
    }
  }

  async function processVersion(version: ContractVersionRead) {
    if (processingVersionId !== null) return;
    setProcessingVersionId(version.id);
    setProcessingError(null);
    setProcessingSuccess(null);
    try {
      await processContractVersion(contractId, version.id);
      setProcessingSuccess(
        `Text extracted and saved for version ${version.version_number}.`,
      );
      await refreshVersions();
    } catch (error: unknown) {
      setProcessingError(
        `Text extraction failed for version ${version.version_number}: ${messageFrom(error)}`,
      );
      await refreshVersions();
    } finally {
      setProcessingVersionId(null);
    }
  }

  const orderedVersions = [...versions].sort(
    (first, second) => first.version_number - second.version_number,
  );
  const currentVersion = orderedVersions.at(-1) ?? null;
  const previousVersions = orderedVersions.slice(0, -1).reverse();

  return (
    <section
      aria-labelledby="contract-versions-heading"
      aria-busy={versionsLoading}
      className="mt-6 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
    >
      <div className="border-b border-slate-100 p-5 sm:p-6">
        <h2
          id="contract-versions-heading"
          className="text-base font-semibold text-slate-950"
        >
          Version history
        </h2>
        <p className="mt-1 text-sm text-slate-500">
          {versionsLoading
            ? "Loading document versions…"
            : `${versions.length} ${versions.length === 1 ? "version" : "versions"}`}
        </p>
      </div>

      <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(18rem,0.8fr)]">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Upload a new version
          </h3>
          <form
            noValidate
            onSubmit={submitVersion}
            className="mt-3 space-y-4"
          >
            <label className="block">
              <span className="text-sm font-medium text-slate-800">
                Contract document
              </span>
              <input
                type="file"
                accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                disabled={uploading}
                onChange={handleFileChange}
                className="mt-1.5 block w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-sm file:font-semibold file:text-slate-700"
              />
            </label>

            {file && (
              <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                Selected file: <span className="font-medium">{file.name}</span>
                <span className="ml-2 text-slate-500">
                  ({formatFileSize(file.size)})
                </span>
              </p>
            )}
            {selectionError && (
              <p role="alert" className="text-sm text-rose-700">
                {selectionError}
              </p>
            )}
            {file && (
              <label className="flex items-start gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={confirmed}
                  disabled={uploading}
                  onChange={(event) => setConfirmed(event.target.checked)}
                  className="mt-0.5 size-4 rounded border-slate-300"
                />
                <span>
                  I confirm uploading this file as the next contract version.
                </span>
              </label>
            )}

            {uploadError && (
              <p role="alert" className="text-sm text-rose-700">
                Version could not be uploaded: {uploadError}
              </p>
            )}
            {uploadSuccess && (
              <p role="status" className="text-sm text-emerald-800">
                {uploadSuccess}
              </p>
            )}
            <button
              type="submit"
              disabled={uploading || versionsLoading || !file || !confirmed}
              className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {uploading ? "Uploading version…" : "Upload new version"}
            </button>
          </form>
        </div>

        <div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-sm font-semibold text-slate-900">
              Contract documents
            </h3>
            {versionsError && (
              <button
                type="button"
                onClick={() => {
                  setVersionsLoading(true);
                  setVersionsError(null);
                  setReloadKey((key) => key + 1);
                }}
                className="text-sm font-semibold text-slate-700 underline underline-offset-4"
              >
                Try again
              </button>
            )}
          </div>

          {versionsError ? (
            <p role="alert" className="mt-3 text-sm text-rose-700">
              Version history could not be loaded: {versionsError}
            </p>
          ) : versionsLoading ? (
            <p role="status" className="mt-3 text-sm text-slate-600">
              Loading document versions…
            </p>
          ) : versions.length === 0 ? (
            <p className="mt-3 rounded-lg bg-slate-50 p-4 text-sm text-slate-600">
              No document versions are available for this contract.
            </p>
          ) : (
            <div className="mt-3 space-y-3">
              {currentVersion && (
                <VersionCard
                  contractId={contractId}
                  version={currentVersion}
                  current
                  downloading={downloadingTarget === "current"}
                  downloadDisabled={downloadingTarget !== null}
                  onDownload={() => void downloadVersion(currentVersion, true)}
                  processing={processingVersionId === currentVersion.id}
                  processingDisabled={processingVersionId !== null}
                  onProcess={() => void processVersion(currentVersion)}
                />
              )}
              {previousVersions.map((version) => (
                <VersionCard
                  contractId={contractId}
                  key={version.id}
                  version={version}
                  current={false}
                  downloading={downloadingTarget === String(version.id)}
                  downloadDisabled={downloadingTarget !== null}
                  onDownload={() => void downloadVersion(version, false)}
                  processing={processingVersionId === version.id}
                  processingDisabled={processingVersionId !== null}
                  onProcess={() => void processVersion(version)}
                />
              ))}
            </div>
          )}

          {downloadError && (
            <p role="alert" className="mt-3 text-sm text-rose-700">
              {downloadError}
            </p>
          )}
          {downloadSuccess && (
            <p role="status" className="mt-3 text-sm text-emerald-800">
              {downloadSuccess}
            </p>
          )}
          {processingError && (
            <p role="alert" className="mt-3 text-sm text-rose-700">
              {processingError}
            </p>
          )}
          {processingSuccess && (
            <p role="status" className="mt-3 text-sm text-emerald-800">
              {processingSuccess}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function VersionCard({
  contractId,
  version,
  current,
  downloading,
  downloadDisabled,
  onDownload,
  processing,
  processingDisabled,
  onProcess,
}: {
  contractId: number;
  version: ContractVersionRead;
  current: boolean;
  downloading: boolean;
  downloadDisabled: boolean;
  onDownload: () => void;
  processing: boolean;
  processingDisabled: boolean;
  onProcess: () => void;
}) {
  return (
    <article
      aria-label={`Version ${version.version_number}${current ? ", current" : ""}`}
      className={`rounded-lg border p-4 ${
        current
          ? "border-slate-400 bg-slate-50"
          : "border-slate-200 bg-white"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-900">
            Version {version.version_number}
            {current && (
              <span className="ml-2 rounded-full bg-slate-800 px-2 py-0.5 text-xs font-medium text-white">
                Current
              </span>
            )}
          </p>
          {version.original_filename && (
            <p className="mt-1 break-all text-sm text-slate-700">
              {version.original_filename}
            </p>
          )}
          {version.uploaded_at && (
            <p className="mt-1 text-xs text-slate-500">
              Uploaded {formatUploadedAt(version.uploaded_at)}
            </p>
          )}
          <p className="mt-1 text-xs text-slate-600">
            Extraction status:{" "}
            <span className="font-medium capitalize">
              {processing ? "processing" : version.processing_status}
            </span>
          </p>
          {version.processing_error && (
            <p className="mt-1 text-xs text-rose-700">
              {version.processing_error}
            </p>
          )}
          {Number.isFinite(version.file_size) && (
            <p className="mt-1 text-xs text-slate-500">
              {formatFileSize(version.file_size)}
            </p>
          )}
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          <Link
            href={`/contracts/${contractId}/versions/${version.id}/understanding`}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-white"
          >
            Understand version {version.version_number}
          </Link>
          <Link
            href={`/contracts/${contractId}/versions/${version.id}/clauses`}
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-sm font-medium text-indigo-900 hover:bg-indigo-100"
          >
            Review clauses
          </Link>
          <Link
            href={`/contracts/${contractId}/versions/${version.id}/risk`}
            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-medium text-rose-900 hover:bg-rose-100"
          >
            Risk intelligence
          </Link>
          <button
            type="button"
            disabled={downloadDisabled}
            onClick={onDownload}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {downloading
              ? "Downloading…"
              : current
                ? "Download current version"
                : `Download version ${version.version_number}`}
          </button>
          <button
            type="button"
            disabled={
              processingDisabled ||
              version.processing_status === "completed" ||
              version.processing_status === "processing"
            }
            onClick={onProcess}
            className="rounded-lg bg-slate-100 px-3 py-2 text-sm font-medium text-slate-800 hover:bg-slate-200 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {processing
              ? "Extracting…"
              : version.processing_status === "failed"
                ? "Retry extraction"
                : version.processing_status === "completed"
                  ? "Extracted"
                  : "Extract text"}
          </button>
        </div>
      </div>
    </article>
  );
}

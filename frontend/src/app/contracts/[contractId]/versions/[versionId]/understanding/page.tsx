"use client";

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { DocumentUnderstandingWorkspace } from "@/components/documents/document-understanding-workspace";

function WorkspacePageContent() {
  const params = useParams<{ contractId: string; versionId: string }>();
  const contractId = Number(params.contractId);
  const versionId = Number(params.versionId);
  return (
    <DocumentUnderstandingWorkspace
      key={`${contractId}-${versionId}`}
      contractId={contractId}
      versionId={versionId}
    />
  );
}

export default function DocumentUnderstandingPage() {
  return (
    <Suspense
      fallback={
        <div role="status" className="py-16 text-center text-sm text-slate-600">
          Loading document understanding workspace…
        </div>
      }
    >
      <WorkspacePageContent />
    </Suspense>
  );
}

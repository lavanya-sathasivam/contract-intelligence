"use client";

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { ClauseIntelligenceWorkspace } from "@/components/clauses/clause-intelligence-workspace";

function ClauseWorkspacePageContent() {
  const params = useParams<{ contractId: string; versionId: string }>();
  const contractId = Number(params.contractId);
  const versionId = Number(params.versionId);
  return (
    <ClauseIntelligenceWorkspace
      key={`${contractId}-${versionId}`}
      contractId={contractId}
      versionId={versionId}
    />
  );
}

export default function ClauseIntelligencePage() {
  return (
    <Suspense
      fallback={
        <div role="status" className="py-16 text-center text-sm text-slate-600">
          Loading Clause Intelligence workspace…
        </div>
      }
    >
      <ClauseWorkspacePageContent />
    </Suspense>
  );
}

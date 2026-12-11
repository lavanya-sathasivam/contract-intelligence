"use client";

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { RiskIntelligenceWorkspace } from "@/components/risk/risk-intelligence-workspace";

function RiskWorkspacePageContent() {
  const params = useParams<{ contractId: string; versionId: string }>();
  const contractId = Number(params.contractId);
  const versionId = Number(params.versionId);
  return (
    <RiskIntelligenceWorkspace
      key={`${contractId}-${versionId}`}
      contractId={contractId}
      versionId={versionId}
    />
  );
}

export default function RiskIntelligencePage() {
  return (
    <Suspense
      fallback={
        <div role="status" className="py-16 text-center text-sm text-slate-600">
          Loading Risk Intelligence workspace…
        </div>
      }
    >
      <RiskWorkspacePageContent />
    </Suspense>
  );
}
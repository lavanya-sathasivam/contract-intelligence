"use client";

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { ClientDetailsPage } from "@/components/clients/client-details-page";

function ClientDetailsContent() {
  const { clientId } = useParams<{ clientId: string }>();
  return <ClientDetailsPage clientId={Number(clientId)} />;
}

export default function ClientDetailsRoute() {
  return (
    <Suspense
      fallback={
        <div role="status" className="py-16 text-center text-sm text-slate-600">
          Loading client details…
        </div>
      }
    >
      <ClientDetailsContent />
    </Suspense>
  );
}

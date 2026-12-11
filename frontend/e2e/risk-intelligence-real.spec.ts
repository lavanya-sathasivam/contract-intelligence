import { expect, test } from "@playwright/test";
import * as fs from "fs";
import * as path from "path";
import {
  cleanupTestDatabase,
  cleanupTestStorage,
  createEmptyTrackedResources,
  createTestBackendConfig,
  runTeardownWithCleanup,
  startTestBackend,
  startTestFrontend,
  type BackendDiagnostics,
  type TestBackendProcess,
  type TestFrontendProcess,
} from "./test-backend-runner";

// Real integration test using the actual FastAPI backend, SQLite database (via Alembic),
// isolated local storage, and an isolated Next.js frontend proxy pointing to the exact
// dynamic port of the verified child backend process.
//
// Run with: cd frontend && npx playwright test e2e/risk-intelligence-real.spec.ts --reporter=line --workers=1

let testBackend: TestBackendProcess | null = null;
let testFrontend: TestFrontendProcess | null = null;
let FRONTEND_URL = "";
let API_URL = "";

let contractId: number;
let versionId: number;
let assessmentId: number;
let findingId: number;
let contractBId: number;
let versionBId: number;

const createdResources = createEmptyTrackedResources();

function trackContractId(id: number) {
  if (!createdResources.contractIds.includes(id)) createdResources.contractIds.push(id);
}
function trackVersionId(id: number) {
  if (!createdResources.versionIds.includes(id)) createdResources.versionIds.push(id);
}
function trackAssessmentId(id: number) {
  if (!createdResources.assessmentIds.includes(id)) createdResources.assessmentIds.push(id);
}
function trackFindingId(id: number) {
  if (!createdResources.findingIds.includes(id)) createdResources.findingIds.push(id);
}
function trackExtractionId(id: number) {
  if (!createdResources.extractionIds.includes(id)) createdResources.extractionIds.push(id);
}
function trackAnalysisId(id: number) {
  if (!createdResources.analysisIds.includes(id)) createdResources.analysisIds.push(id);
}
function trackStructureId(id: number) {
  if (!createdResources.structureIds.includes(id)) createdResources.structureIds.push(id);
}
function trackNormalizationId(id: number) {
  if (!createdResources.normalizationIds.includes(id)) createdResources.normalizationIds.push(id);
}
function trackClauseId(id: number) {
  if (!createdResources.clauseIds.includes(id)) createdResources.clauseIds.push(id);
}
function trackQualityAssessmentId(id: number) {
  if (!createdResources.qualityAssessmentIds.includes(id)) {
    createdResources.qualityAssessmentIds.push(id);
  }
}
function trackRiskReviewEventId(id: number) {
  if (!createdResources.riskReviewEventIds.includes(id)) {
    createdResources.riskReviewEventIds.push(id);
  }
}
function trackStorageKey(key: string) {
  if (!createdResources.storageKeys.includes(key)) createdResources.storageKeys.push(key);
}

async function apiRequest<T>(apiPath: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_URL}${apiPath}`, {
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
    ...options,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(`API ${options.method || "GET"} ${apiPath} failed: ${response.status} ${text}`);
  }

  if (response.status === 204) {
    return {} as T;
  }

  return response.json();
}

async function waitForAssessmentComplete(
  cid: number,
  vid: number,
  aid: number,
  timeoutMs = 30000,
): Promise<void> {
  const startTime = Date.now();
  while (Date.now() - startTime < timeoutMs) {
    try {
      const status = await apiRequest<{ status: string }>(
        `/contracts/${cid}/versions/${vid}/risk-assessments/${aid}`,
      );
      if (status.status === "completed") {
        return;
      }
      if (status.status === "failed") {
        throw new Error(`Assessment ${aid} failed`);
      }
    } catch {
      // Assessment might not be accessible yet
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Assessment ${aid} did not complete within ${timeoutMs}ms`);
}

async function waitForCurrentAssessment(
  cid: number,
  vid: number,
  expectedAssessmentId: number,
  timeoutMs = 30000,
): Promise<void> {
  const startTime = Date.now();
  while (Date.now() - startTime < timeoutMs) {
    try {
      const status = await apiRequest<{ current_assessment_id: number; is_current: boolean }>(
        `/contracts/${cid}/versions/${vid}/risk-assessments`,
      );
      if (status.current_assessment_id === expectedAssessmentId) {
        return;
      }
    } catch {
      // ignore transient error while polling
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Current assessment did not update to ${expectedAssessmentId} within ${timeoutMs}ms`);
}

function createMinimalPdf(): Uint8Array {
  const text =
    "1. Indemnification\n\nSupplier shall indemnify and defend Customer against third-party claims.\n\n2. Limitation of Liability\n\nNeither party's aggregate liability shall not exceed fees paid.";
  const stream = `BT /F1 12 Tf 72 720 Td (${text.replace(/\n/g, "\\n")}) Tj ET`;
  const objects = [
    `<< /Type /Catalog /Pages 2 0 R >>`,
    `<< /Type /Pages /Kids [3 0 R] /Count 1 >>`,
    `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>`,
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    `<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>`,
  ];
  let document = "%PDF-1.4\n";
  const offsets: number[] = [];
  for (let i = 0; i < objects.length; i++) {
    offsets.push(document.length);
    document += `${i + 1} 0 obj\n${objects[i]}\nendobj\n`;
  }
  const xrefOffset = document.length;
  document += `xref\n0 ${objects.length + 1}\n`;
  document += "0000000000 65535 f \n";
  for (const offset of offsets) {
    document += `${offset.toString().padStart(10, "0")} 00000 n \n`;
  }
  document += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;
  return new TextEncoder().encode(document);
}

async function getPersistedStorageKey(dbPath: string, vid: number): Promise<string> {
  const sqlite3 = await import("sqlite3").then((m) => m.default);
  const db = new sqlite3.Database(dbPath);
  try {
    const row = await new Promise<{ storage_key?: string } | undefined>((resolve, reject) => {
      db.get("SELECT storage_key FROM contract_versions WHERE id = ?", [vid], (err, r) => {
        if (err) reject(err);
        else resolve(r as { storage_key?: string } | undefined);
      });
    });
    if (!row || typeof row.storage_key !== "string" || !row.storage_key.trim()) {
      throw new Error(`Missing persisted storage_key for contract_versions.id=${vid}`);
    }
    return row.storage_key;
  } finally {
    await new Promise<void>((resolve) => db.close(() => resolve()));
  }
}

async function createContractWithFile(
  title: string,
  filename: string,
): Promise<{ contractId: number; versionId: number; storageKey: string }> {
  if (!testBackend) {
    throw new Error("Test backend not initialized");
  }
  const pdfContent = createMinimalPdf();
  const formData = new FormData();
  const blob = new Blob([pdfContent], { type: "application/pdf" });
  formData.append("file", blob, filename);
  formData.append("title", title);
  formData.append("status", "Draft");

  const response = await fetch(`${API_URL}/contracts`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    const errText = await response.text();
    throw new Error(`POST /contracts failed: ${response.status} ${errText}`);
  }
  const result = (await response.json()) as { id: number };

  const cid = result.id;
  trackContractId(cid);
  const versions = await apiRequest<Array<{ id: number }>>(`/contracts/${cid}/versions`);
  const vid = versions[0].id;
  trackVersionId(vid);

  const storageKey = await getPersistedStorageKey(testBackend.dbPath, vid);
  const expectedFile = path.join(testBackend.storageRoot, storageKey);
  if (!fs.existsSync(expectedFile)) {
    throw new Error(`Expected uploaded file at ${expectedFile} in isolated test storage root`);
  }
  trackStorageKey(storageKey);
  return { contractId: cid, versionId: vid, storageKey };
}

async function runPipelineForContract(
  title: string,
  filename: string,
): Promise<{
  contractId: number;
  versionId: number;
  assessmentId: number;
  findings: Array<{ id: number }>;
}> {
  const created = await createContractWithFile(title, filename);
  const cid = created.contractId;
  const vid = created.versionId;

  const processResult = await apiRequest<{ extraction_id: number }>(
    `/contracts/${cid}/versions/${vid}/process`,
    { method: "POST" },
  );
  if (processResult.extraction_id) trackExtractionId(processResult.extraction_id);

  const structureResult = await apiRequest<{ id: number }>(
    `/contracts/${cid}/versions/${vid}/structure`,
    { method: "POST" },
  );
  if (structureResult.id) trackStructureId(structureResult.id);

  const normalizeResult = await apiRequest<{ id: number }>(
    `/contracts/${cid}/versions/${vid}/normalize`,
    { method: "POST" },
  );
  if (normalizeResult.id) trackNormalizationId(normalizeResult.id);

  const qualityResult = await apiRequest<{ id: number }>(
    `/contracts/${cid}/versions/${vid}/quality`,
    { method: "POST" },
  );
  if (qualityResult.id) trackQualityAssessmentId(qualityResult.id);

  const clauseResult = await apiRequest<{
    current_analysis: { id: number; clauses: Array<{ id: number }> };
  }>(`/contracts/${cid}/versions/${vid}/clauses`, { method: "POST" });
  if (clauseResult.current_analysis?.id) trackAnalysisId(clauseResult.current_analysis.id);
  if (clauseResult.current_analysis?.clauses) {
    for (const clause of clauseResult.current_analysis.clauses) {
      trackClauseId(clause.id);
    }
  }

  const riskResult = await apiRequest<{ current_assessment_id: number }>(
    `/contracts/${cid}/versions/${vid}/risk-assessments`,
    { method: "POST" },
  );
  const aid = riskResult.current_assessment_id;
  trackAssessmentId(aid);

  const findings = await apiRequest<Array<{ id: number }>>(
    `/contracts/${cid}/versions/${vid}/risk-assessments/${aid}/findings`,
  );
  for (const finding of findings) {
    trackFindingId(finding.id);
  }

  return { contractId: cid, versionId: vid, assessmentId: aid, findings };
}

async function createTestData() {
  console.log("[Real Test] Creating test data via verified test backend API...");

  const contractA = await runPipelineForContract(
    "Real Integration Test Contract A",
    "test-contract.pdf",
  );
  contractId = contractA.contractId;
  versionId = contractA.versionId;
  assessmentId = contractA.assessmentId;
  expect(contractA.findings.length).toBeGreaterThan(0);
  findingId = contractA.findings[0].id;
  console.log(
    `[Real Test] Contract A ready: contractId=${contractId}, versionId=${versionId}, assessmentId=${assessmentId}, findings=${contractA.findings.length}`,
  );

  const contractB = await runPipelineForContract(
    "Real Integration Test Contract B",
    "test-contract-b.pdf",
  );
  contractBId = contractB.contractId;
  versionBId = contractB.versionId;
  console.log(
    `[Real Test] Contract B ready: contractBId=${contractBId}, versionBId=${versionBId}, findings=${contractB.findings.length}`,
  );
}

test.describe.configure({ retries: 0 });

test.describe.serial("Risk Intelligence - Real Integration Test", () => {
  test.beforeAll(async () => {
    test.setTimeout(120000);
    const config = createTestBackendConfig();
    console.log(`[Real Test] Starting isolated test run ${config.testRunId}`);

    try {
      testBackend = await startTestBackend(config);
      API_URL = `http://127.0.0.1:${testBackend.config.port}/api`;

      testFrontend = await startTestFrontend({
        backendPort: testBackend.config.port,
        testRunId: testBackend.config.testRunId,
        expectedBackendPid: testBackend.pid,
        expectedDatabaseIdentity: testBackend.expectedDatabaseIdentity,
        expectedStorageIdentity: testBackend.expectedStorageIdentity,
      });
      FRONTEND_URL = testFrontend.baseUrl;

      console.log(
        `[Real Test] Verified isolation: runId=${testBackend.config.testRunId}, backendPid=${testBackend.pid}, backendPort=${testBackend.config.port}, frontendPort=${testFrontend.port}, alembic=${testBackend.diagnostics.alembic_revision}`,
      );

      await createTestData();
    } catch (setupError) {
      const backendToStop = testBackend;
      const frontendToStop = testFrontend;
      testFrontend = null;
      testBackend = null;

      await runTeardownWithCleanup({
        initialError: setupError,
        cleanupDatabase: backendToStop
          ? () =>
              cleanupTestDatabase({
                dbPath: backendToStop.dbPath,
                expectedDbPath: backendToStop.dbPath,
                resources: createdResources,
              })
          : undefined,
        cleanupStorage: backendToStop
          ? () =>
              cleanupTestStorage({
                storageRoot: backendToStop.storageRoot,
                trackedKeys: createdResources.storageKeys,
                removeStorageRoot: true,
              })
          : undefined,
        frontend: frontendToStop,
        backend: backendToStop,
      });
    }
  });

  test.afterAll(async () => {
    const backendToStop = testBackend;
    const frontendToStop = testFrontend;
    testFrontend = null;
    testBackend = null;

    if (!backendToStop && !frontendToStop) {
      return;
    }

    await runTeardownWithCleanup({
      cleanupDatabase: backendToStop
        ? () =>
            cleanupTestDatabase({
              dbPath: backendToStop.dbPath,
              expectedDbPath: backendToStop.dbPath,
              resources: createdResources,
            })
        : undefined,
      cleanupStorage: backendToStop
        ? () =>
            cleanupTestStorage({
              storageRoot: backendToStop.storageRoot,
              trackedKeys: createdResources.storageKeys,
              removeStorageRoot: true,
            })
        : undefined,
      frontend: frontendToStop,
      backend: backendToStop,
    });
    console.log("[Real Test] Teardown and strict cleanup verification completed");
  });

  test("frontend proxy routes to the exact verified child backend process", async () => {
    expect(testBackend).not.toBeNull();
    expect(testFrontend).not.toBeNull();

    const response = await fetch(`${FRONTEND_URL}/api/__test/diagnostics`, {
      cache: "no-store",
    });
    expect(response.status).toBe(200);
    const diag = (await response.json()) as BackendDiagnostics;
    expect(diag.test_run_id).toBe(testBackend!.config.testRunId);
    expect(diag.pid).toBe(testBackend!.pid);
    expect(diag.database_identity).toBe(testBackend!.expectedDatabaseIdentity);
    expect(diag.storage_identity).toBe(testBackend!.expectedStorageIdentity);
    expect(diag.alembic_revision).toBe("0012_risk_intelligence");
  });

  test("submits a review decision through the frontend and verifies persistence", async ({
    page,
  }) => {
    test.setTimeout(90000);
    await page.goto(`${FRONTEND_URL}/contracts/${contractId}/versions/${versionId}/risk`);

    await expect(page.getByText("Risk Intelligence", { exact: true })).toBeVisible({
      timeout: 45000,
    });
    await expect(page.getByText("Real Integration Test Contract A")).toBeVisible();
    await expect(page.locator("p", { hasText: "Version 1 · test-contract.pdf" })).toBeVisible();

    await expect(page.getByText("Assessment lifecycle")).toBeVisible();
    await expect(page.getByText("Latest attempt: completed")).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(`Current assessment #${assessmentId}`)).toBeVisible();

    await expect(page.getByRole("heading", { name: "Findings" })).toBeVisible();
    await expect(page.getByRole("listitem")).toHaveCount(2, { timeout: 10000 });

    await page.getByRole("listitem").first().click();
    await expect(page.getByText("Finding detail")).toBeVisible();

    await page.getByRole("combobox", { name: "Set review decision" }).selectOption("confirmed");
    await page
      .getByLabel("Annotation (optional, max 5,000 characters)")
      .fill("Real integration test review - confirmed via Playwright.");
    await page.getByRole("button", { name: "Save review" }).click();

    await expect(page.getByText("Review history")).toBeVisible({ timeout: 10000 });
    await expect(page.locator("p", { hasText: "confirmed ·" })).toBeVisible();
    await expect(
      page.locator(".mt-1.text-slate-600", {
        hasText: "Real integration test review - confirmed via Playwright.",
      }),
    ).toBeVisible();
    await expect(
      page.getByText("Reviewer identity is not captured by this application."),
    ).toBeVisible();

    // Track created review event ID(s) for strict database cleanup verification
    const reviewResp = await apiRequest<{ history: Array<{ id: number }> }>(
      `/contracts/${contractId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}/reviews`,
    );
    for (const ev of reviewResp.history) {
      trackRiskReviewEventId(ev.id);
    }

    await page.reload();

    await expect(page.getByText("Risk Intelligence", { exact: true })).toBeVisible({
      timeout: 30000,
    });
    await expect(page.getByText("Real Integration Test Contract A")).toBeVisible();
    await expect(page.getByText("Latest attempt: completed")).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole("listitem")).toHaveCount(2, { timeout: 10000 });

    await page.getByRole("listitem").first().click();

    await expect(page.getByText("Review history")).toBeVisible({ timeout: 10000 });
    await expect(page.locator("p", { hasText: "confirmed ·" })).toBeVisible();
    await expect(
      page.locator(".mt-1.text-slate-600", {
        hasText: "Real integration test review - confirmed via Playwright.",
      }),
    ).toBeVisible();
  });

  test("historical assessment cannot accept new review", async ({ page }) => {
    const rerunResult = await apiRequest<{ current_assessment_id: number }>(
      `/contracts/${contractId}/versions/${versionId}/risk-assessments?rerun=true`,
      { method: "POST" },
    );
    const newAssessmentId = rerunResult.current_assessment_id;
    trackAssessmentId(newAssessmentId);

    await waitForAssessmentComplete(contractId, versionId, newAssessmentId);
    await waitForCurrentAssessment(contractId, versionId, newAssessmentId);

    // Track findings created by the rerun assessment
    const rerunFindings = await apiRequest<Array<{ id: number }>>(
      `/contracts/${contractId}/versions/${versionId}/risk-assessments/${newAssessmentId}/findings`,
    );
    for (const f of rerunFindings) {
      trackFindingId(f.id);
    }

    await page.goto(`${FRONTEND_URL}/contracts/${contractId}/versions/${versionId}/risk`);
    await expect(page.getByText("Risk Intelligence", { exact: true })).toBeVisible({
      timeout: 30000,
    });

    await page.reload();
    await expect(page.getByText("Risk Intelligence", { exact: true })).toBeVisible({
      timeout: 30000,
    });

    await expect(
      page.getByText(new RegExp(`Current assessment #${newAssessmentId} uses`)),
    ).toBeVisible({ timeout: 20000 });

    await page
      .getByRole("combobox", { name: "Select risk assessment" })
      .selectOption(String(assessmentId));

    await expect(
      page.getByText("This is a historical or superseded assessment. It is read-only."),
    ).toBeVisible({ timeout: 5000 });
    await expect(page.getByRole("listitem")).toHaveCount(2, { timeout: 10000 });

    await page.getByRole("listitem").first().click();

    await expect(page.getByText("Historical assessment is read-only.")).toBeVisible({
      timeout: 5000,
    });
    await expect(page.getByRole("button", { name: "Save review" })).toBeDisabled();
    await expect(page.getByRole("combobox", { name: "Set review decision" })).toBeDisabled();
  });

  test("version ownership enforcement - Contract B cannot access Contract A's version", async ({
    page,
  }) => {
    await page.goto(`${FRONTEND_URL}/contracts/${contractBId}/versions/${versionId}/risk`);

    await expect(page.getByText("Risk workspace unavailable")).toBeVisible({ timeout: 10000 });
    await expect(
      page.getByText(new RegExp(`Version ${versionId} not found for contract ${contractBId}`)),
    ).toBeVisible();
  });

  test("version ownership enforcement - risk assessment execution blocked for mismatched version", async () => {
    try {
      await apiRequest(`/contracts/${contractBId}/versions/${versionId}/risk-assessments`, {
        method: "POST",
      });
      throw new Error("Expected 404 but request succeeded");
    } catch (error: unknown) {
      expect((error as Error).message).toContain("404");
    }

    try {
      await apiRequest(
        `/contracts/${contractBId}/versions/${versionId}/risk-assessments/${assessmentId}/findings`,
      );
      throw new Error("Expected 404 but request succeeded");
    } catch (error: unknown) {
      expect((error as Error).message).toContain("404");
    }

    try {
      await apiRequest(
        `/contracts/${contractBId}/versions/${versionId}/risk-assessments/${assessmentId}/findings/${findingId}/reviews`,
        {
          method: "POST",
          body: JSON.stringify({ decision: "confirmed" }),
        },
      );
      throw new Error("Expected 404 but request succeeded");
    } catch (error: unknown) {
      expect((error as Error).message).toContain("404");
    }
  });
});

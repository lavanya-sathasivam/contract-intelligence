import { expect, test, type Page, type Route } from "@playwright/test";

const contractId = 771;
const versionId = 772;
const analysisId = 773;
const timestamp = "2026-12-06T10:00:00Z";
const contract = {
  id: contractId,
  title: "Northwind Services Agreement",
  client_id: null,
  client: null,
  effective_date: null,
  expiration_date: null,
  status: "Active",
  category_id: null,
  category: null,
  tags: [],
  version_count: 1,
  created_at: timestamp,
  updated_at: timestamp,
};
const version = {
  id: versionId,
  version_number: 1,
  original_filename: "services-agreement.pdf",
  content_type: "application/pdf",
  file_size: 1200,
  sha256: "abc",
  processing_status: "completed",
  processing_started_at: timestamp,
  processing_completed_at: timestamp,
  processing_error: null,
  uploaded_at: timestamp,
};

function clause(overrides: Record<string, unknown> = {}) {
  return {
    id: 801,
    parent_clause_id: null,
    source_order: 0,
    hierarchy_level: 0,
    clause_number: "1",
    heading: "Payment",
    text: "Customer shall pay each undisputed invoice within thirty days.",
    category: "Payment",
    classification_rule: "heading_alias",
    classification_evidence: "Heading matches Payment.",
    boundary_rule: "explicit_section",
    boundary_evidence: "1. PAYMENT",
    boundary_uncertainty_reason: null,
    boundary_confidence: 0.92,
    classification_confidence: 0.91,
    uncertain: false,
    classification_status: "classified",
    segment_type: "clause",
    source_spans: [
      {
        id: 811,
        source_block_id: 821,
        span_order: 0,
        start_char: 0,
        end_char: 68,
        page_number: 1,
      },
    ],
    ...overrides,
  };
}

const clauses = [
  clause(),
  clause({
    id: 802,
    parent_clause_id: 801,
    source_order: 1,
    hierarchy_level: 1,
    clause_number: "1.1",
    heading: "Late payment",
    text: "Overdue sums accrue interest at one percent per month.",
    category: "Unclassified",
    classification_rule: null,
    classification_evidence: null,
    boundary_rule: "numbered_heading",
    boundary_evidence: "1.1 Late payment",
    boundary_uncertainty_reason: "Numbering does not conclusively establish a clause.",
    boundary_confidence: 0.68,
    classification_confidence: null,
    uncertain: true,
    classification_status: "unclassified",
    source_spans: [
      {
        id: 812,
        source_block_id: 821,
        span_order: 0,
        start_char: 69,
        end_char: 123,
        page_number: 1,
      },
    ],
  }),
  clause({
    id: 803,
    source_order: 2,
    hierarchy_level: 0,
    clause_number: null,
    heading: null,
    text: "Introductory language retained without a confirmed clause boundary.",
    category: "Unclassified",
    classification_status: "unclassified",
    classification_confidence: null,
    uncertain: true,
    segment_type: "unassigned",
    boundary_rule: "unassigned_without_boundary",
    boundary_uncertainty_reason: "No confident section boundary was found.",
    source_spans: [
      {
        id: 813,
        source_block_id: 821,
        span_order: 0,
        start_char: 124,
        end_char: 190,
        page_number: 1,
      },
    ],
  }),
];

function analysis(status: "completed" | "superseded" = "completed") {
  return {
    id: analysisId,
    contract_version_id: versionId,
    source_extraction_id: 824,
    source_structure_id: 825,
    source_normalization_id: null,
    ruleset_version: "1.1",
    status,
    started_at: timestamp,
    completed_at: timestamp,
    failure_detail: null,
    classification_ruleset_version: "1.0",
    classified_at: timestamp,
    clauses,
    source_coverage_status: "has_unassigned",
    source_coverage_errors: [],
    source_coverage: [
      {
        source_block_id: 821,
        block_index: 0,
        page_number: 1,
        text_length: 190,
        represented_ranges: [],
        unassigned_ranges: [],
        uncovered_ranges: [],
        uncovered_non_whitespace_char_count: 0,
      },
    ],
  };
}

function statusPayload(selected: ReturnType<typeof analysis> | null) {
  const history = selected ? [selected] : [];
  return {
    contract_id: contractId,
    version_id: versionId,
    source_extraction_id: 824,
    status: selected?.status ?? "pending",
    latest_attempt_id: selected?.id ?? null,
    failure_detail: null,
    current_analysis: selected?.status === "completed" ? selected : null,
    analysis_history: history,
  };
}

function reviewSummary(
  review: Record<string, unknown> | null = null,
  isCurrent = true,
) {
  return {
    contract_id: contractId,
    version_id: versionId,
    analysis_id: analysisId,
    is_current: isCurrent,
    clauses: clauses.map((item) => ({
      contract_id: contractId,
      version_id: versionId,
      clause_id: item.id,
      analysis_id: analysisId,
      is_current: isCurrent,
      review_status: item.id === 801 ? review?.review_status ?? null : null,
      corrections: item.id === 801 ? review?.corrections ?? {} : {},
      history: item.id === 801 ? review?.history ?? [] : [],
    })),
  };
}

async function fulfill(route: Route, status: number, body: unknown) {
  await route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

async function stubWorkspace(
  page: Page,
  selected: ReturnType<typeof analysis> | null,
  reviewHistory: Record<string, unknown> | null = null,
  isCurrent = true,
) {
  await page.route("**/api/contracts/771", (route) => fulfill(route, 200, contract));
  await page.route("**/api/contracts/771/versions", (route) => fulfill(route, 200, [version]));
  await page.route("**/api/contracts/771/versions/772/clauses/reviews*", (route) =>
    fulfill(route, 200, reviewSummary(reviewHistory, isCurrent)),
  );
  await page.route("**/api/contracts/771/versions/772/clauses", async (route) => {
    if (route.request().method() === "POST") {
      await fulfill(route, 200, statusPayload(analysis()));
    } else {
      await fulfill(route, 200, statusPayload(selected));
    }
  });
}

test("clause workspace filters, navigates evidence and saves a separate correction", async ({ page }) => {
  let savedReview: Record<string, unknown> | null = null;
  await stubWorkspace(page, analysis());
  await page.route("**/api/contracts/771/versions/772/clauses/reviews*", (route) =>
    fulfill(route, 200, reviewSummary(savedReview)),
  );
  await page.route("**/api/contracts/771/versions/772/clauses/801/reviews", async (route) => {
    if (route.request().method() !== "POST") {
      await fulfill(route, 200, reviewSummary(savedReview));
      return;
    }
    const body = route.request().postDataJSON() as Record<string, unknown>;
    const event = {
      id: 991,
      clause_id: 801,
      analysis_id: analysisId,
      review_status: body.review_status,
      corrections: {
        category: body.category,
        heading: body.heading,
        parent_clause_id: body.parent_clause_id,
        corrected_text: body.corrected_text,
      },
      changed_fields: ["category", "heading", "corrected_text", "review_status"],
      created_at: timestamp,
    };
    savedReview = {
      review_status: body.review_status,
      corrections: event.corrections,
      history: [event],
    };
    await fulfill(route, 200, {
      contract_id: contractId,
      version_id: versionId,
      clause_id: 801,
      analysis_id: analysisId,
      is_current: true,
      ...savedReview,
    });
  });

  await page.goto(`/contracts/${contractId}/versions/${versionId}/clauses`);
  await expect(page.getByText("Clause Intelligence", { exact: true })).toBeVisible();
  await expect(page.getByRole("treeitem")).toHaveCount(3);
  await page.getByRole("combobox", { name: "Filter by classification status" }).selectOption("unclassified");
  await expect(page.getByRole("treeitem")).toHaveCount(3);
  await page.getByRole("searchbox", { name: "Search clauses" }).fill("late payment");
  await expect(page.getByRole("treeitem")).toHaveCount(2);
  await page.getByRole("button", { name: "Select clause 1.1" }).click();
  await expect(page.getByText(/Boundary uncertainty:/)).toBeVisible();
  await expect(page.getByText("Page 1")).toBeVisible();
  await expect(page.getByText("zero-based Unicode code points")).toBeVisible();
  await page.getByRole("searchbox", { name: "Search clauses" }).fill("");
  await page.getByRole("button", { name: "Select clause 3" }).click();
  await expect(page.getByText("This source text was retained but not assigned to a confirmed clause.")).toBeVisible();

  await page.getByRole("combobox", { name: "Filter by classification status" }).selectOption("all");
  await page.getByRole("button", { name: "Select clause 1", exact: true }).click();
  await page.getByLabel("Corrected category").selectOption("Termination");
  await page.getByLabel("Corrected heading").fill("Termination and payment adjustment");
  await page.getByLabel("Corrected text representation").fill("Corrected wording retained apart from the source.");
  await page.getByRole("combobox", { name: "Set clause review status" }).selectOption("reviewed");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(page.getByText("Lawyer-corrected text representation")).toBeVisible();
  await expect(page.getByRole("heading", { name: "1 Termination and payment adjustment" })).toBeVisible();
  await expect(page.getByText(/Changed: category, heading, corrected_text/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Clause evidence" }).getByText("Customer shall pay each undisputed invoice within thirty days.", { exact: true })).toBeVisible();
});

test("superseded analyses render corrections read-only", async ({ page }) => {
  const old = analysis("superseded");
  const history = {
    review_status: "reviewed",
    corrections: { heading: "Reviewed historical heading" },
    history: [
      {
        id: 992,
        clause_id: 801,
        analysis_id: analysisId,
        review_status: "reviewed",
        corrections: { heading: "Reviewed historical heading" },
        changed_fields: ["heading", "review_status"],
        created_at: timestamp,
      },
    ],
  };
  await stubWorkspace(page, old, history, false);
  await page.goto(`/contracts/${contractId}/versions/${versionId}/clauses`);
  await expect(page.getByText("This is a historical or superseded analysis. It is read-only.")).toBeVisible();
  await page.getByRole("button", { name: "Select clause 1", exact: true }).click();
  await expect(page.getByText("Historical analysis is read-only.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save review" })).toBeDisabled();
  await expect(page.getByText("Correction history")).toBeVisible();
});

test("failed analysis load can be retried", async ({ page }) => {
  await stubWorkspace(page, null);
  let failed = false;
  await page.route("**/api/contracts/771/versions/772/clauses", async (route) => {
    if (route.request().method() === "POST") {
      await fulfill(route, 200, statusPayload(analysis()));
    } else if (!failed) {
      failed = true;
      await fulfill(route, 500, { detail: "Clause analysis could not be loaded." });
    } else {
      await fulfill(route, 200, statusPayload(null));
    }
  });
  await page.goto(`/contracts/${contractId}/versions/${versionId}/clauses`);
  await expect(page.locator('p[role="alert"]')).toContainText("Clause analysis could not be loaded.");
  await page.getByRole("button", { name: "Run clause analysis" }).click();
  await expect(page.getByRole("treeitem")).toHaveCount(3);
});

test("large clause outlines stay virtualized and searchable", async ({ page }) => {
  const largeAnalysis = analysis();
  largeAnalysis.clauses = Array.from({ length: 1200 }, (_item, index) =>
    clause({
      id: 10_000 + index,
      source_order: index,
      clause_number: String(index + 1),
      heading: `Service term ${index + 1}`,
      text: `Supplier shall provide deliverable ${index + 1} in accordance with schedule ${index + 1}.`,
      source_spans: [],
    }),
  );
  await stubWorkspace(page, largeAnalysis);
  const started = Date.now();
  await page.goto(`/contracts/${contractId}/versions/${versionId}/clauses`);
  await expect(page.getByText("1200 segments", { exact: false })).toBeVisible();
  const loadTimeMs = Date.now() - started;
  console.log(`Rendered 1,200 synthetic clauses in ${loadTimeMs} ms`);
  expect(loadTimeMs).toBeLessThan(10_000);
  await expect(page.getByRole("treeitem")).toHaveCount(16);
  await page.getByRole("searchbox", { name: "Search clauses" }).fill("deliverable 1199");
  await expect(page.getByRole("treeitem")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Select clause 1199" })).toBeVisible();
});

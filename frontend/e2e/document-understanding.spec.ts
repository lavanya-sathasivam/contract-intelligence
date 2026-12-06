import { expect, test, type Page, type Route } from "@playwright/test";
import type {
  ContractVersionExtractionRead,
  ContractVersionNormalizationRead,
  ContractVersionQualityAssessmentRead,
  ContractVersionRead,
  ContractVersionStructureRead,
} from "../src/lib/api/types";

const contractId = 71;
const uploadedAt = "2026-12-05T12:00:00Z";
const contract = {
  id: contractId,
  title: "Versioned Contract",
  client_id: null,
  client: null,
  effective_date: null,
  expiration_date: null,
  status: "Active" as const,
  category_id: null,
  category: null,
  tags: [],
  version_count: 2,
  created_at: uploadedAt,
  updated_at: uploadedAt,
};

function version(
  id: number,
  versionNumber: number,
  filename: string,
  status: ContractVersionRead["processing_status"] = "completed",
): ContractVersionRead {
  return {
    id,
    version_number: versionNumber,
    original_filename: filename,
    content_type: filename.endsWith(".docx")
      ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
      : "application/pdf",
    file_size: 128,
    sha256: `${versionNumber}`.repeat(64),
    processing_status: status,
    processing_started_at: status === "completed" ? uploadedAt : null,
    processing_completed_at: status === "completed" ? uploadedAt : null,
    processing_error: null,
    uploaded_at: uploadedAt,
  };
}

function extraction(
  versionId: number,
  text: string,
  pageNumber: number | null = 1,
): ContractVersionExtractionRead {
  return {
    contract_id: contractId,
    version_id: versionId,
    status: "completed",
    extracted_at: uploadedAt,
    error: null,
    blocks: [
      {
        block_index: 0,
        block_type: pageNumber === null ? "paragraph" : "page",
        page_number: pageNumber,
        text,
        paragraph_style: null,
        list_format: null,
        list_level: null,
      },
    ],
  };
}

function structure(
  versionId: number,
  pageNumber: number | null,
): ContractVersionStructureRead {
  return {
    contract_id: contractId,
    version_id: versionId,
    source_extraction_id: 500 + versionId,
    status: "completed",
    error: null,
    started_at: uploadedAt,
    recognized_at: uploadedAt,
    elements: [
      {
        id: 901 + versionId,
        source_block_id: 1,
        block_order: 0,
        element_order: 0,
        element_type: "heading",
        text: "Payment terms",
        section_number: "2",
        parent_id: null,
        hierarchy_level: 1,
        page_number: pageNumber,
        confidence: 0.58,
        uncertain: true,
      },
      {
        id: 902 + versionId,
        source_block_id: 1,
        block_order: 0,
        element_order: 1,
        element_type: "paragraph",
        text: "Payment is due within 30 days.",
        section_number: null,
        parent_id: 901 + versionId,
        hierarchy_level: 2,
        page_number: pageNumber,
        confidence: 0.99,
        uncertain: false,
      },
    ],
  };
}

function normalization(
  versionId: number,
  text: string,
  pageNumber: number | null,
): ContractVersionNormalizationRead {
  return {
    contract_id: contractId,
    version_id: versionId,
    source_extraction_id: 500 + versionId,
    source_structure_id: 600 + versionId,
    status: "completed",
    error: null,
    ruleset_version: "v1",
    started_at: uploadedAt,
    completed_at: uploadedAt,
    blocks: [
      {
        id: 1001 + versionId,
        source_extraction_block_id: 1,
        unit_index: 0,
        block_order: 0,
        block_type: "page",
        page_number: pageNumber,
        normalized_text: text,
        source_structure_element_ids: [901 + versionId, 902 + versionId],
      },
    ],
  };
}

function quality(
  versionId: number,
  pageNumber: number | null,
): ContractVersionQualityAssessmentRead {
  return {
    contract_id: contractId,
    version_id: versionId,
    source_extraction_id: 500 + versionId,
    source_structure_id: 600 + versionId,
    status: "completed",
    quality_level: "warnings",
    error: null,
    block_count: 1,
    non_whitespace_char_count: 42,
    started_at: uploadedAt,
    assessed_at: uploadedAt,
    scope_note:
      "Extraction quality signals do not assess legal completeness, accuracy, or correctness.",
    warnings: [
      {
        id: 1201 + versionId,
        warning_index: 0,
        code: "NEAR_EMPTY_CONTENT",
        severity: "warning",
        explanation: "Only a small amount of text was extracted.",
        source_extraction_block_id: 1,
        page_number: pageNumber,
      },
    ],
  };
}

type VersionData = {
  version: ContractVersionRead;
  extraction: ContractVersionExtractionRead | null;
  structure: ContractVersionStructureRead | null;
  normalization: ContractVersionNormalizationRead | null;
  quality: ContractVersionQualityAssessmentRead | null;
};

function completedData(
  versionRead: ContractVersionRead,
  extractedText: string,
): VersionData {
  const pageNumber = versionRead.content_type === "application/pdf" ? 1 : null;
  return {
    version: versionRead,
    extraction: extraction(versionRead.id, extractedText, pageNumber),
    structure: structure(versionRead.id, pageNumber),
    normalization: normalization(
      versionRead.id,
      `Normalized: ${extractedText}`,
      pageNumber,
    ),
    quality: quality(versionRead.id, pageNumber),
  };
}

function fulfillJson(route: Route, status: number, body: unknown) {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

async function routeWorkspaceApi(
  page: Page,
  states: Map<number, VersionData>,
  options: { delayContract?: boolean; failFirstProcess?: boolean } = {},
) {
  let failFirstProcess = options.failFirstProcess ?? false;
  let releaseContract: (() => void) | null = null;
  let signalContractPaused: () => void = () => {};
  const contractPaused = new Promise<void>((resolve) => {
    signalContractPaused = resolve;
  });
  const requests: { method: string; path: string }[] = [];

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname;
    requests.push({ method, path });

    if (method === "GET" && path === `/api/contracts/${contractId}`) {
      if (options.delayContract && releaseContract === null) {
        await new Promise<void>((resolve) => {
          releaseContract = resolve;
          signalContractPaused();
        });
      }
      await fulfillJson(route, 200, contract);
      return;
    }
    if (
      method === "GET" &&
      ["/api/clients", "/api/categories"].includes(path)
    ) {
      await fulfillJson(route, 200, []);
      return;
    }
    if (
      method === "GET" &&
      path === `/api/contracts/${contractId}/versions`
    ) {
      await fulfillJson(
        route,
        200,
        [...states.values()].map((state) => state.version),
      );
      return;
    }

    const match =
      /^\/api\/contracts\/(\d+)\/versions\/(\d+)(?:\/(process|extraction|structure|normalize|normalization|quality))?$/.exec(
        path,
      );
    if (!match) {
      await fulfillJson(route, 501, { detail: `Unexpected request: ${path}` });
      return;
    }
    const requestedContractId = Number(match[1]);
    const versionId = Number(match[2]);
    const resource = match[3] ?? "";
    const state = states.get(versionId);
    if (requestedContractId !== contractId || !state) {
      await fulfillJson(route, 404, { detail: "Contract version not found." });
      return;
    }

    if (resource === "process" && method === "POST") {
      if (failFirstProcess) {
        failFirstProcess = false;
        state.version.processing_status = "failed";
        state.version.processing_error = "The stored document is missing.";
        await fulfillJson(route, 422, {
          detail: "The stored document is missing.",
        });
        return;
      }
      state.version.processing_status = "completed";
      state.version.processing_error = null;
      state.version.processing_completed_at = uploadedAt;
      state.extraction ??= extraction(
        versionId,
        `Extracted text for version ${state.version.version_number}.`,
      );
      state.structure = {
        ...structure(versionId, null),
        status: "pending",
        started_at: null,
        recognized_at: null,
        elements: [],
      };
      state.normalization = {
        contract_id: contractId,
        version_id: versionId,
        source_extraction_id: 500 + versionId,
        source_structure_id: null,
        status: "pending",
        error: null,
        ruleset_version: "v1",
        started_at: null,
        completed_at: null,
        blocks: [],
      };
      state.quality = {
        contract_id: contractId,
        version_id: versionId,
        source_extraction_id: 500 + versionId,
        source_structure_id: null,
        status: "pending",
        quality_level: null,
        error: null,
        block_count: null,
        non_whitespace_char_count: null,
        started_at: null,
        assessed_at: null,
        scope_note:
          "Extraction quality signals do not assess legal completeness, accuracy, or correctness.",
        warnings: [],
      };
      await fulfillJson(route, 200, state.version);
      return;
    }
    if (resource === "extraction" && method === "GET") {
      if (state.extraction) await fulfillJson(route, 200, state.extraction);
      else await fulfillJson(route, 409, { detail: "Extraction is pending." });
      return;
    }
    if (resource === "structure") {
      if (method === "POST") {
        state.structure = structure(
          versionId,
          state.version.content_type === "application/pdf" ? 1 : null,
        );
        await fulfillJson(route, 200, state.structure);
      } else {
        await fulfillJson(
          route,
          200,
          state.structure ?? {
            contract_id: contractId,
            version_id: versionId,
            source_extraction_id: 500 + versionId,
            status: "pending",
            error: null,
            started_at: null,
            recognized_at: null,
            elements: [],
          },
        );
      }
      return;
    }
    if (resource === "normalize" && method === "POST") {
      state.normalization = normalization(
        versionId,
        `Normalized: ${state.extraction?.blocks[0]?.text ?? ""}`,
        state.version.content_type === "application/pdf" ? 1 : null,
      );
      await fulfillJson(route, 200, state.normalization);
      return;
    }
    if (resource === "normalization" && method === "GET") {
      await fulfillJson(
        route,
        200,
        state.normalization ?? {
          contract_id: contractId,
          version_id: versionId,
          source_extraction_id: 500 + versionId,
          source_structure_id: null,
          status: "pending",
          error: null,
          ruleset_version: "v1",
          started_at: null,
          completed_at: null,
          blocks: [],
        },
      );
      return;
    }
    if (resource === "quality" && method === "POST") {
      state.quality = quality(
        versionId,
        state.version.content_type === "application/pdf" ? 1 : null,
      );
      await fulfillJson(route, 200, state.quality);
      return;
    }
    if (resource === "quality" && method === "GET") {
      await fulfillJson(
        route,
        200,
        state.quality ?? {
          contract_id: contractId,
          version_id: versionId,
          source_extraction_id: 500 + versionId,
          source_structure_id: null,
          status: "pending",
          quality_level: null,
          error: null,
          block_count: null,
          non_whitespace_char_count: null,
          started_at: null,
          assessed_at: null,
          scope_note:
            "Extraction quality signals do not assess legal completeness, accuracy, or correctness.",
          warnings: [],
        },
      );
      return;
    }
    await fulfillJson(route, 405, { detail: "Method not allowed." });
  });

  return {
    requests,
    contractPaused,
    releaseContract: () => releaseContract?.(),
  };
}

test("opens a selected historical version, switches versions, and reloads saved results", async ({
  page,
}) => {
  const states = new Map<number, VersionData>([
    [101, completedData(version(101, 1, "original.pdf"), "Text from version one.")],
    [102, completedData(version(102, 2, "current.docx"), "Text from version two.")],
  ]);
  const { requests } = await routeWorkspaceApi(page, states);

  await page.goto(`/contracts/${contractId}`);
  await page.getByRole("link", { name: "Understand version 1" }).click();
  await expect(page.getByRole("heading", { name: "Versioned Contract" })).toBeVisible();
  await expect(page.getByText("Text from version one.", { exact: true })).toBeVisible();
  await expect(page.getByText("Uncertain · 58%")).toBeVisible();
  await expect(
    page.getByText("Only a small amount of text was extracted."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Normalized" }).click();
  await expect(
    page.getByText("Normalized: Text from version one.", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Original" }).click();

  await page
    .locator('select[aria-label="Select contract version"]:visible')
    .selectOption("102");
  await expect(page).toHaveURL(
    `/contracts/${contractId}/versions/102/understanding`,
  );
  const textPanel = page.getByRole("region", { name: "Document text" });
  await expect(
    textPanel.getByText("Text from version two.", { exact: true }),
  ).toBeVisible();
  await expect(
    textPanel.getByText("Text from version one.", { exact: true }),
  ).toHaveCount(0);
  await expect(textPanel.getByText("Page 1", { exact: true })).toHaveCount(0);

  await page
    .locator('select[aria-label="Select contract version"]:visible')
    .selectOption("101");
  await expect(page.getByText("Text from version one.", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("Text from version one.", { exact: true })).toBeVisible();
  expect(
    requests.some(
      ({ method, path }) =>
        method === "GET" &&
        path === `/api/contracts/${contractId}/versions/101/extraction`,
    ),
  ).toBe(true);
});

test("runs real processing stages in order, retries failures, and gates prerequisites", async ({
  page,
}) => {
  const pendingVersion = version(101, 1, "original.pdf", "pending");
  const states = new Map<number, VersionData>([
    [
      101,
      {
        version: pendingVersion,
        extraction: null,
        structure: null,
        normalization: null,
        quality: null,
      },
    ],
  ]);
  const { requests, contractPaused, releaseContract } =
    await routeWorkspaceApi(page, states, {
      delayContract: true,
      failFirstProcess: true,
    });
  const contractRequest = page.waitForRequest(
    (request) =>
      new URL(request.url()).pathname === `/api/contracts/${contractId}`,
  );
  await page.goto(
    `/contracts/${contractId}/versions/101/understanding`,
    { waitUntil: "domcontentloaded" },
  );
  await expect(
    page.getByRole("status").filter({
      hasText: "Loading document understanding workspace",
    }),
  ).toBeVisible();
  await contractRequest;
  await contractPaused;
  releaseContract();
  await expect(
    page.getByText("Run validation and extraction to view document text."),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Recognize structure" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Normalize text" }),
  ).toHaveCount(0);

  await page.getByRole("button", { name: "Validate and extract" }).click();
  await expect(
    page.getByRole("button", { name: "Retry extraction" }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: "Processing workflow" })
      .getByRole("alert")
      .filter({ hasText: "The stored document is missing." }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Retry extraction" }).click();
  await expect(
    page.getByText("Extracted text for version 1.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Recognize structure" }),
  ).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "Normalize text" }),
  ).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "Assess quality" }),
  ).toHaveCount(0);

  await page.getByRole("button", { name: "Recognize structure" }).click();
  await expect(page.getByText("Payment terms")).toBeVisible();
  await page.getByRole("button", { name: "Normalize text" }).click();
  await page.getByRole("button", { name: "Normalized" }).click();
  await expect(
    page.getByText("Normalized: Extracted text for version 1.", {
      exact: true,
    }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Assess quality" }).click();
  await expect(
    page.getByText("Only a small amount of text was extracted."),
  ).toBeVisible();

  await page.reload();
  await expect(
    page.getByText("Extracted text for version 1.", { exact: true }),
  ).toBeVisible();
  expect(
    requests
      .filter(({ method }) => method === "POST")
      .map(({ path }) => path.split("/").pop()),
  ).toEqual(["process", "process", "structure", "normalize", "quality"]);
});

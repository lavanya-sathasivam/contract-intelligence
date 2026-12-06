import { expect, test, type Page, type Route } from "@playwright/test";
import type { ContractVersionRead } from "../src/lib/api/types";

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
  contentType = "application/pdf",
): ContractVersionRead {
  return {
    id,
    version_number: versionNumber,
    original_filename: filename,
    content_type: contentType,
    file_size: 128,
    sha256: `${versionNumber}`.repeat(64),
    processing_status: "pending" as const,
    processing_started_at: null,
    processing_completed_at: null,
    processing_error: null,
    uploaded_at: uploadedAt,
  };
}

function trackApiResponses(page: Page) {
  const responses: { method: string; path: string; status: number }[] = [];
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.pathname.startsWith("/api/")) {
      responses.push({
        method: response.request().method(),
        path: url.pathname,
        status: response.status(),
      });
    }
  });
  return responses;
}

function fulfillJson(route: Route, status: number, body: unknown) {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

test("validates and confirms a new version upload, then refreshes complete history", async ({
  page,
}) => {
  const responses = trackApiResponses(page);
  const versions = [version(101, 1, "original.pdf"), version(102, 2, "second.docx")];
  let failUpload = true;
  let holdNextSuccessfulUpload = false;
  let releaseUpload: () => void = () => {
    throw new Error("The successful upload was not paused.");
  };
  let uploadCount = 0;
  let uploadBody = "";
  let versionListRequests = 0;

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    if (method === "GET" && path === `/api/contracts/${contractId}`) {
      await fulfillJson(route, 200, contract);
    } else if (method === "GET" && path === `/api/contracts/${contractId}/versions`) {
      versionListRequests += 1;
      await fulfillJson(route, 200, versions);
    } else if (method === "POST" && path === `/api/contracts/${contractId}/versions`) {
      uploadCount += 1;
      uploadBody = request.postData() ?? "";
      if (failUpload) {
        await fulfillJson(route, 503, {
          detail: "Version service temporarily unavailable.",
        });
        return;
      }

      if (holdNextSuccessfulUpload) {
        holdNextSuccessfulUpload = false;
        await new Promise<void>((resolve) => {
          releaseUpload = resolve;
        });
      }
      const newVersion = version(103, 3, "revised.pdf");
      versions.push(newVersion);
      await fulfillJson(route, 201, newVersion);
    } else if (
      method === "GET" &&
      ["/api/clients", "/api/categories"].includes(path)
    ) {
      await fulfillJson(route, 200, []);
    } else {
      await fulfillJson(route, 501, { detail: `Unexpected request: ${method} ${path}` });
    }
  });

  await page.goto(`/contracts/${contractId}`);
  await expect(page.getByRole("article", { name: "Version 2, current" })).toBeVisible();
  await expect(page.getByRole("article", { name: "Version 1" })).toBeVisible();
  const initialHistoryRequestCount = versionListRequests;

  const fileInput = page.getByLabel("Contract document");
  await fileInput.setInputFiles({
    name: "unsupported.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not a contract"),
  });
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Choose a PDF or DOCX file.",
    }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload new version" })).toBeDisabled();

  await fileInput.setInputFiles({
    name: "empty.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.alloc(0),
  });
  await expect(
    page.locator('[role="alert"]').filter({ hasText: "This file is empty." }),
  ).toBeVisible();

  await fileInput.setInputFiles({
    name: "replacement.docx",
    mimeType:
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    buffer: Buffer.from("mock DOCX bytes"),
  });
  await expect(page.getByText("Selected file: replacement.docx")).toBeVisible();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Choose a PDF or DOCX file.",
    }),
  ).toHaveCount(0);

  await fileInput.setInputFiles({
    name: "revised.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.4 test document"),
  });
  await expect(page.getByText("Selected file: revised.pdf")).toBeVisible();
  const confirmation = page.getByLabel(
    "I confirm uploading this file as the next contract version.",
  );
  await expect(confirmation).not.toBeChecked();
  const uploadButton = page.getByRole("button", { name: "Upload new version" });
  await expect(uploadButton).toBeDisabled();
  await confirmation.check();
  await expect(uploadButton).toBeEnabled();

  const failedUploadResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname ===
        `/api/contracts/${contractId}/versions`,
  );
  await uploadButton.click();
  expect((await failedUploadResponse).status()).toBe(503);
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Version could not be uploaded:",
    }),
  ).toContainText("Version could not be uploaded: Version service temporarily unavailable.");
  await expect(
    page.getByRole("status").filter({
      hasText: "Version 3 uploaded successfully.",
    }),
  ).toHaveCount(0);
  await expect(uploadButton).toBeEnabled();
  await expect(page.getByText("Selected file: revised.pdf")).toBeVisible();

  failUpload = false;
  holdNextSuccessfulUpload = true;
  const successfulUploadResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname ===
        `/api/contracts/${contractId}/versions`,
  );
  await uploadButton.click();
  await expect(
    page.getByRole("button", { name: "Uploading version…" }),
  ).toBeDisabled();
  await page
    .locator("form")
    .filter({ has: fileInput })
    .evaluate((form: HTMLFormElement) => form.requestSubmit());
  await expect.poll(() => uploadCount).toBe(2);
  releaseUpload?.();
  expect((await successfulUploadResponse).status()).toBe(201);
  await expect(
    page.getByRole("status").filter({
      hasText: "Version 3 uploaded successfully.",
    }),
  ).toBeVisible();
  await expect(page.getByRole("article", { name: "Version 3, current" })).toBeVisible();
  await expect(page.getByRole("article", { name: "Version 2" })).toBeVisible();
  await expect(page.getByRole("article", { name: "Version 1" })).toBeVisible();
  await expect(page.getByText("original.pdf", { exact: true })).toBeVisible();
  await expect(page.getByText("second.docx", { exact: true })).toBeVisible();
  expect(versionListRequests).toBeGreaterThan(initialHistoryRequestCount);
  expect(uploadBody).toContain('name="file"');
  expect(uploadBody).not.toContain('name="title"');
  expect(uploadBody).not.toContain('name="status"');
  expect(
    responses
      .filter(
        ({ method, path }) =>
          method === "POST" &&
          path === `/api/contracts/${contractId}/versions`,
      )
      .map(({ status }) => status),
  ).toEqual([503, 201]);
});

test("reports version history failures, retries, and handles empty history", async ({
  page,
}) => {
  const responses = trackApiResponses(page);
  let failHistory = true;
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "GET" && path === `/api/contracts/${contractId}`) {
      await fulfillJson(route, 200, { ...contract, version_count: 0 });
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/versions`
    ) {
      await fulfillJson(
        route,
        failHistory ? 503 : 200,
        failHistory ? { detail: "History service unavailable." } : [],
      );
    } else if (
      request.method() === "GET" &&
      ["/api/clients", "/api/categories"].includes(path)
    ) {
      await fulfillJson(route, 200, []);
    } else {
      await fulfillJson(route, 501, { detail: `Unexpected request: ${path}` });
    }
  });

  await page.goto(`/contracts/${contractId}`);
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Version history could not be loaded:",
    }),
  ).toContainText(
    "Version history could not be loaded: History service unavailable.",
  );
  const history = page.locator(
    'section[aria-labelledby="contract-versions-heading"]',
  );
  await expect(history).toHaveAttribute("aria-busy", "false");
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();

  failHistory = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(
    page.getByText("No document versions are available for this contract."),
  ).toBeVisible();
  await expect(history).toHaveAttribute("aria-busy", "false");
  await expect(page.getByRole("button", { name: "Download current version" })).toHaveCount(0);
  const historyStatuses = responses
    .filter(
      ({ method, path }) =>
        method === "GET" &&
        path === `/api/contracts/${contractId}/versions`,
    )
    .map(({ status }) => status);
  expect(historyStatuses).toContain(503);
  expect(historyStatuses.at(-1)).toBe(200);
});

test("validates and retries a selected historical version independently", async ({
  page,
}) => {
  const historical: ContractVersionRead = {
    ...version(101, 1, "original.pdf"),
    processing_status: "failed" as const,
    processing_error: "The stored document is missing.",
  };
  const current = version(102, 2, "current.docx");
  const versions = [historical, current];
  let failProcessing = true;
  const processRequests: string[] = [];

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "GET" && path === `/api/contracts/${contractId}`) {
      await fulfillJson(route, 200, contract);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/versions`
    ) {
      await fulfillJson(route, 200, versions);
    } else if (
      request.method() === "POST" &&
      path === `/api/contracts/${contractId}/versions/101/process`
    ) {
      processRequests.push(path);
      if (failProcessing) {
        await fulfillJson(route, 422, {
          detail: "The stored document is missing.",
        });
      } else {
        historical.processing_status = "completed";
        historical.processing_error = null;
        historical.processing_completed_at = uploadedAt;
        await fulfillJson(route, 200, historical);
      }
    } else if (
      request.method() === "GET" &&
      ["/api/clients", "/api/categories"].includes(path)
    ) {
      await fulfillJson(route, 200, []);
    } else {
      await fulfillJson(route, 501, { detail: `Unexpected request: ${path}` });
    }
  });

  await page.goto(`/contracts/${contractId}`);
  const historicalArticle = page.getByRole("article", { name: "Version 1" });
  const currentArticle = page.getByRole("article", {
    name: "Version 2, current",
  });
  await expect(historicalArticle).toContainText("Extraction status: failed");
  await expect(currentArticle).toContainText("Extraction status: pending");
  const retry = historicalArticle.getByRole("button", {
    name: "Retry extraction",
  });
  await retry.click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Text extraction failed" }),
  ).toContainText("The stored document is missing.");

  failProcessing = false;
  await retry.click();
  await expect(
    page.getByRole("status").filter({
      hasText: "Text extracted and saved for version 1.",
    }),
  ).toBeVisible();
  await expect(historicalArticle).toContainText("Extraction status: completed");
  await expect(currentArticle).toContainText("Extraction status: pending");
  expect(processRequests).toEqual([
    `/api/contracts/${contractId}/versions/101/process`,
    `/api/contracts/${contractId}/versions/101/process`,
  ]);
});

test("current and previous downloads surface failures and recover with backend filenames", async ({
  page,
}) => {
  const responses = trackApiResponses(page);
  const versions = [version(101, 1, "original.pdf"), version(102, 2, "second.docx")];
  let failCurrentDownload = true;
  let failPreviousDownload = true;
  let downloads = 0;
  page.on("download", () => {
    downloads += 1;
  });

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "GET" && path === `/api/contracts/${contractId}`) {
      await fulfillJson(route, 200, contract);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/versions`
    ) {
      await fulfillJson(route, 200, versions);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/versions/102/download`
    ) {
      if (failCurrentDownload) {
        await fulfillJson(route, 503, { detail: "Current file unavailable." });
      } else {
        await route.fulfill({
          status: 200,
          contentType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          headers: {
            "Content-Disposition":
              "attachment; filename*=UTF-8''Current%20Contract.docx",
          },
          body: "current-version",
        });
      }
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/versions/101/download`
    ) {
      if (failPreviousDownload) {
        await fulfillJson(route, 503, { detail: "Previous file unavailable." });
      } else {
        await route.fulfill({
          status: 200,
          contentType: "application/pdf",
          body: "previous-version",
        });
      }
    } else if (
      request.method() === "GET" &&
      ["/api/clients", "/api/categories"].includes(path)
    ) {
      await fulfillJson(route, 200, []);
    } else {
      await fulfillJson(route, 501, { detail: `Unexpected request: ${path}` });
    }
  });

  await page.goto(`/contracts/${contractId}`);
  const currentButton = page.getByRole("button", {
    name: "Download current version",
  });
  await currentButton.click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "The current contract document could not be downloaded:",
    }),
  ).toContainText(
    "The current contract document could not be downloaded: Current file unavailable.",
  );
  await expect(
    page.getByRole("status").filter({ hasText: "Download started:" }),
  ).toHaveCount(0);
  await expect(currentButton).toBeEnabled();
  expect(downloads).toBe(0);

  failCurrentDownload = false;
  const currentDownloadPromise = page.waitForEvent("download");
  await currentButton.click();
  const currentDownload = await currentDownloadPromise;
  expect(currentDownload.suggestedFilename()).toBe("Current Contract.docx");
  await expect(
    page.getByRole("status").filter({
      hasText: "Download started: Current Contract.docx",
    }),
  ).toBeVisible();

  const previousButton = page.getByRole("button", {
    name: "Download version 1",
  });
  await previousButton.click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Version 1 could not be downloaded:",
    }),
  ).toContainText(
    "Version 1 could not be downloaded: Previous file unavailable.",
  );
  await expect(
    page.getByRole("status").filter({ hasText: "Download started:" }),
  ).toHaveCount(0);
  await expect(previousButton).toBeEnabled();

  failPreviousDownload = false;
  const previousDownloadPromise = page.waitForEvent("download");
  await previousButton.click();
  const previousDownload = await previousDownloadPromise;
  expect(previousDownload.suggestedFilename()).toBe("original.pdf");
  await expect(
    page.getByRole("status").filter({ hasText: "Download started: original.pdf" }),
  ).toBeVisible();
  expect(
    responses
      .filter(
        ({ method, path }) =>
          method === "GET" && path.endsWith("/download"),
      )
      .map(({ status }) => status),
  ).toEqual([503, 200, 503, 200]);
  await expect(page.getByRole("article", { name: "Version 1" })).toBeVisible();
});

test("downloads the sole current version through the original document endpoint", async ({
  page,
}) => {
  const responses = trackApiResponses(page);
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "GET" && path === `/api/contracts/${contractId}`) {
      await fulfillJson(route, 200, { ...contract, version_count: 1 });
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/versions`
    ) {
      await fulfillJson(route, 200, [version(101, 1, "original.pdf")]);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${contractId}/download`
    ) {
      await route.fulfill({
        status: 200,
        contentType: "application/pdf",
        headers: { "Content-Disposition": 'attachment; filename="original.pdf"' },
        body: "original-version",
      });
    } else if (
      request.method() === "GET" &&
      ["/api/clients", "/api/categories"].includes(path)
    ) {
      await fulfillJson(route, 200, []);
    } else {
      await fulfillJson(route, 501, { detail: `Unexpected request: ${path}` });
    }
  });

  await page.goto(`/contracts/${contractId}`);
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download current version" }).click();
  expect((await downloadPromise).suggestedFilename()).toBe("original.pdf");
  expect(responses).toContainEqual({
    method: "GET",
    path: `/api/contracts/${contractId}/download`,
    status: 200,
  });
});

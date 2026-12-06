import { expect, test, type Route } from "@playwright/test";

const docxContentType =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const docxBytes = Buffer.from(
  "UEsDBBQAAAAIAFq1hV15bjPX6AAAAK0BAAATAAAAW0NvbnRlbnRfVHlwZXNdLnhtbH1QyU7DMBD9FWuuKHHggBCK0wPLETiUDxjZk8SqN3nc0v49Tlt6QIXjzFv1+tXeO7GjzDYGBbdtB4KCjsaGScHn+rV5AMEFg0EXAyk4EMNq6NeHRCyqNrCCuZT0KCXrmTxyGxOFiowxeyz1zJNMqDc4kbzrunupYygUSlMWDxj6Zxpx64p42df3qUcmxyCeTsQlSwGm5KzGUnG5C+ZXSnNOaKvyyOHZJr6pBJBXExbk74Cz7r0Ok60h8YG5vKGvLPkVs5Em6q2vyvZ/mys94zhaTRf94pZy1MRcF/euvSAebfjpL49zD99QSwMEFAAAAAgAWrWFXZv9N+qtAAAAKQEAAAsAAABfcmVscy8ucmVsc43POw7CMAwG4KtE3mlaBoRQ0y4IqSsqB7ASN61oHkrCo7cnAwNFDIy2f3+W6/ZpZnanECdnBVRFCYysdGqyWsClP232wGJCq3B2lgQsFKFt6jPNmPJKHCcfWTZsFDCm5A+cRzmSwVg4TzZPBhcMplwGzT3KK2ri27Lc8fBpwNpknRIQOlUB6xdP/9huGCZJRydvhmz6ceIrkWUMmpKAhwuKq3e7yCzwpuarF5sXUEsDBBQAAAAIAFq1hV0a/wECrQAAAOwAAAARAAAAd29yZC9kb2N1bWVudC54bWxFjjFuwzAMRa8iaI/ldCgKw3aQJXOH5gAqxSYGLFIg2Tq5fSV36PII8oOPHE+PvLofFF2YJn/seu+QgNNCt8lfPy6HN+/UIqW4MuHkn6j+NI/bkBi+M5K5KiAdtsnfzcoQgsIdc9SOC1LNvlhytNrKLWwsqQgDqlZ/XsNL37+GHBfyTfnJ6dlqaZAGm88AWOp9QGeo5oDJJIKNoaWNsnPfUQR7l7AP/mTh/9H5F1BLAQIUABQAAAAIAFq1hV15bjPX6AAAAK0BAAATAAAAAAAAAAAAAACAAQAAAABbQ29udGVudF9UeXBlc10ueG1sUEsBAhQAFAAAAAgAWrWFXZv9N+qtAAAAKQEAAAsAAAAAAAAAAAAAAIABGQEAAF9yZWxzLy5yZWxzUEsBAhQAFAAAAAgAWrWFXRr/AQKtAAAA7AAAABEAAAAAAAAAAAAAAIAB7wEAAHdvcmQvZG9jdW1lbnQueG1sUEsFBgAAAAADAAMAuQAAAMsCAAAAAA==",
  "base64",
);

const timestamp = "2026-12-05T12:00:00Z";
const docxContract = {
  id: 501,
  title: "DOCX Acceptance Contract",
  client_id: null,
  client: null,
  effective_date: null,
  expiration_date: null,
  status: "Active" as const,
  category_id: null,
  category: null,
  tags: [],
  version_count: 1,
  created_at: timestamp,
  updated_at: timestamp,
};
const docxVersion = {
  id: 701,
  version_number: 1,
  original_filename: "acceptance-contract.docx",
  content_type: docxContentType,
  file_size: docxBytes.length,
  sha256: "a".repeat(64),
  processing_status: "pending" as const,
  processing_started_at: null,
  processing_completed_at: null,
  processing_error: null,
  uploaded_at: timestamp,
};

function fulfillJson(
  route: Route,
  status: number,
  body: unknown,
) {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

test("uploads a DOCX contract through the UI and downloads it from details", async ({
  page,
}) => {
  let uploadedMultipart = "";

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;

    if (request.method() === "GET" && ["/api/clients", "/api/categories", "/api/tags"].includes(path)) {
      await fulfillJson(route, 200, []);
    } else if (
      request.method() === "POST" &&
      path === "/api/contracts/suggestions"
    ) {
      await fulfillJson(route, 200, {
        suggestions: {
          title: { value: null, status: "unavailable", reason: null },
          client: { value: null, status: "unavailable", reason: null },
          effective_date: {
            value: null,
            status: "unavailable",
            reason: null,
          },
          expiration_date: {
            value: null,
            status: "unavailable",
            reason: null,
          },
        },
      });
    } else if (
      request.method() === "POST" &&
      path === "/api/contracts"
    ) {
      uploadedMultipart =
        request.postDataBuffer()?.toString("latin1") ?? "";
      await fulfillJson(route, 201, docxContract);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${docxContract.id}`
    ) {
      await fulfillJson(route, 200, docxContract);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${docxContract.id}/versions`
    ) {
      await fulfillJson(route, 200, [docxVersion]);
    } else if (
      request.method() === "GET" &&
      path === `/api/contracts/${docxContract.id}/download`
    ) {
      await route.fulfill({
        status: 200,
        contentType: docxContentType,
        headers: {
          "Content-Disposition":
            'attachment; filename="acceptance-contract.docx"',
        },
        body: docxBytes,
      });
    } else {
      await fulfillJson(route, 500, {
        detail: `Unexpected request: ${request.method()} ${path}`,
      });
    }
  });

  await page.goto("/contracts/new");
  const fileInput = page.locator('input[type="file"]');
  await fileInput.setInputFiles({
    name: "acceptance-contract.docx",
    mimeType: docxContentType,
    buffer: docxBytes,
  });
  await expect(page.getByText("acceptance-contract.docx", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Analyze document" }).click();
  await expect(
    page.getByRole("heading", { name: "Confirm contract details" }),
  ).toBeVisible();
  const metadataSection = page.locator(
    'section[aria-labelledby="metadata-heading"]',
  );
  await metadataSection
    .locator('input[type="text"]')
    .first()
    .fill(docxContract.title);
  await metadataSection.locator("select").nth(1).selectOption("Active");

  const createResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/contracts",
  );
  await page.getByRole("button", { name: "Create contract" }).click();
  expect((await createResponse).status()).toBe(201);
  expect(uploadedMultipart).toContain(docxBytes.toString("latin1"));
  expect(uploadedMultipart).toContain('filename="acceptance-contract.docx"');
  expect(uploadedMultipart).toContain(docxContentType);
  await expect(
    page.getByRole("heading", { name: "Contract created", exact: true }),
  ).toBeVisible();

  await page.getByRole("link", { name: "View contract details" }).click();
  await expect(
    page.getByRole("heading", { name: docxContract.title, exact: true }),
  ).toBeVisible();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download current version" }).click();
  expect((await downloadPromise).suggestedFilename()).toBe(
    "acceptance-contract.docx",
  );
});

test("applies the effective-date upper bound and excludes later contracts", async ({
  page,
}) => {
  const matchingContract = {
    ...docxContract,
    id: 601,
    title: "Within Effective-Date Bound",
    effective_date: "2025-06-30",
  };
  const laterContract = {
    ...docxContract,
    id: 602,
    title: "Outside Effective-Date Bound",
    effective_date: "2025-07-01",
  };
  let appliedUpperBound: string | null = null;

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (
      request.method() === "GET" &&
      ["/api/clients", "/api/categories", "/api/tags"].includes(url.pathname)
    ) {
      await fulfillJson(route, 200, []);
    } else if (
      request.method() === "GET" &&
      url.pathname === "/api/contracts"
    ) {
      const upperBound = url.searchParams.get("effective_date_to");
      if (upperBound) {
        appliedUpperBound = upperBound;
        const filtered = [matchingContract, laterContract].filter(
          (contract) =>
            contract.effective_date !== null &&
            contract.effective_date <= upperBound,
        );
        await fulfillJson(route, 200, filtered);
      } else {
        await fulfillJson(route, 200, [matchingContract, laterContract]);
      }
    } else {
      await fulfillJson(route, 500, {
        detail: `Unexpected request: ${request.method()} ${url.pathname}`,
      });
    }
  });

  await page.goto("/");
  const matchingRow = page.getByRole("rowheader", {
    name: matchingContract.title,
    exact: true,
  });
  const laterRow = page.getByRole("rowheader", {
    name: laterContract.title,
    exact: true,
  });
  await expect(matchingRow).toBeVisible();
  await expect(laterRow).toBeVisible();

  await page.getByLabel("To").first().fill("2025-06-30");
  const filteredResponse = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      response.request().method() === "GET" &&
      url.pathname === "/api/contracts" &&
      url.searchParams.has("effective_date_to")
    );
  });
  await page.getByRole("button", { name: "Apply filters" }).click();
  expect((await filteredResponse).status()).toBe(200);
  expect(appliedUpperBound).toBe("2025-06-30");
  await expect(matchingRow).toBeVisible();
  await expect(laterRow).toHaveCount(0);
});

test("shows the empty dashboard and keeps navigation and creation available", async ({
  page,
}) => {
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (
      request.method() === "GET" &&
      ["/api/contracts", "/api/clients", "/api/categories", "/api/tags"].includes(
        path,
      )
    ) {
      await fulfillJson(route, 200, []);
    } else {
      await fulfillJson(route, 500, {
        detail: `Unexpected request: ${request.method()} ${path}`,
      });
    }
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "No contracts yet" })).toBeVisible();
  await expect(
    page.getByText("Contract records will appear here when they are available."),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "New contract", exact: true }),
  ).toBeVisible();

  await page.getByRole("link", { name: "New contract", exact: true }).click();
  await expect(page).toHaveURL(/\/contracts\/new$/);
  await expect(
    page.getByRole("heading", { name: "New contract", exact: true }),
  ).toBeVisible();

  for (const [label, pathname] of [
    ["Clients", "/clients"],
    ["Categories", "/categories"],
    ["Tags", "/tags"],
    ["Contracts", "/"],
  ] as const) {
    await page.getByRole("link", { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${pathname.replace("/", "\\/")}$`));
    await expect(page.getByRole("main")).toBeVisible();
  }
  await expect(page.getByRole("heading", { name: "No contracts yet" })).toBeVisible();
});

import { expect, test } from "@playwright/test";

const apiOrigin = process.env.API_URL ?? "http://127.0.0.1:8000";

function pdfWithContractText(lines: string[]): Buffer {
  const streamLines = ["BT", "/F1 12 Tf", "72 720 Td"];
  for (let index = 0; index < lines.length; index += 1) {
    const escaped = lines[index].replaceAll("\\", "\\\\").replaceAll("(", "\\(").replaceAll(")", "\\)");
    streamLines.push(`(${escaped}) Tj`, "0 -18 Td");
  }
  streamLines.push("ET");
  const stream = Buffer.from(streamLines.join("\n"), "ascii");
  const objects = [
    Buffer.from("<< /Type /Catalog /Pages 2 0 R >>", "ascii"),
    Buffer.from("<< /Type /Pages /Kids [3 0 R] /Count 1 >>", "ascii"),
    Buffer.from("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>", "ascii"),
    Buffer.concat([
      Buffer.from(`<< /Length ${stream.length} >>\nstream\n`, "ascii"),
      stream,
      Buffer.from("\nendstream", "ascii"),
    ]),
    Buffer.from("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", "ascii"),
  ];
  const chunks: Buffer[] = [Buffer.from("%PDF-1.4\n", "ascii")];
  const offsets = [0];
  let currentOffset = chunks[0].length;
  for (const [index, object] of objects.entries()) {
    offsets.push(currentOffset);
    const chunk = Buffer.concat([
      Buffer.from(`${index + 1} 0 obj\n`, "ascii"),
      object,
      Buffer.from("\nendobj\n", "ascii"),
    ]);
    chunks.push(chunk);
    currentOffset += chunk.length;
  }
  const xrefOffset = currentOffset;
  const xref = ["xref", `0 ${objects.length + 1}`, "0000000000 65535 f "];
  for (const offset of offsets.slice(1)) xref.push(`${String(offset).padStart(10, "0")} 00000 n `);
  chunks.push(Buffer.from(
    `${xref.join("\n")}\ntrailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
    "ascii",
  ));
  return Buffer.concat(chunks);
}

test("live PDF pipeline opens in the lawyer workspace and persists a correction", async ({ page, request }) => {
  test.skip(process.env.RUN_LIVE_INTEGRATION !== "1", "Requires a temporary PostgreSQL-backed API on API_URL.");

  const pdf = pdfWithContractText([
    "SERVICES AGREEMENT",
    "This agreement is made between Acme Services and Northwind Customer.",
    "1. PAYMENT",
    "Customer shall pay each undisputed invoice within thirty days after receipt.",
    "2. CONFIDENTIALITY",
    "Each party shall protect confidential information received from the other party.",
    "The parties will sign this agreement on the effective date stated above.",
  ]);
  const created = await request.post(`${apiOrigin}/api/contracts`, {
    multipart: {
      title: "M7 live lawyer workflow",
      status: "Draft",
      file: {
        name: "m7-live-agreement.pdf",
        mimeType: "application/pdf",
        buffer: pdf,
      },
    },
  });
  expect(created.status(), await created.text()).toBe(201);
  const contract = await created.json();
  const versionsResponse = await request.get(`${apiOrigin}/api/contracts/${contract.id}/versions`);
  expect(versionsResponse.status()).toBe(200);
  const [version] = await versionsResponse.json();
  const endpoint = `${apiOrigin}/api/contracts/${contract.id}/versions/${version.id}`;

  for (const resource of ["process", "structure", "normalize"]) {
    const response = await request.post(`${endpoint}/${resource}`);
    expect(response.status(), `${resource}: ${await response.text()}`).toBe(200);
  }
  const analysisResponse = await request.post(`${endpoint}/clauses`);
  expect(analysisResponse.status(), await analysisResponse.text()).toBe(200);
  const state = await analysisResponse.json();
  const analysis = state.current_analysis;
  expect(analysis.status).toBe("completed");
  expect(analysis.classification_ruleset_version).toBeTruthy();
  expect(analysis.source_coverage_status).not.toBe("invalid");
  expect(analysis.clauses.some((item: { source_spans: unknown[] }) => item.source_spans.length > 0)).toBe(true);

  await page.goto(`/contracts/${contract.id}/versions/${version.id}/clauses`);
  await expect(page.getByRole("heading", { name: contract.title })).toBeVisible();
  await expect(page.getByText("Current successful analysis", { exact: false })).toBeVisible();
  await page.getByRole("searchbox", { name: "Search clauses" }).fill("payment");
  const matchingRows = page.getByRole("treeitem");
  await expect(matchingRows.first()).toBeVisible();
  await matchingRows.first().getByRole("button", { name: /Select clause/ }).click();
  await expect(page.getByRole("region", { name: "Clause evidence" })).toContainText("Classification evidence");
  await expect(page.getByRole("region", { name: "Clause evidence" })).toContainText("Source references");

  await page.getByRole("textbox", { name: "Corrected heading" }).fill("Reviewed payment terms");
  await page.getByRole("textbox", { name: "Corrected text representation" }).fill(
    "The customer pays each invoice within thirty calendar days after receipt.",
  );
  await page.getByRole("combobox", { name: "Set clause review status" }).selectOption("reviewed");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(page.getByText("Lawyer-corrected text representation")).toBeVisible();

  const selectedClause = analysis.clauses.find((item: { heading: string | null }) => item.heading === "PAYMENT") ?? analysis.clauses[0];
  const reviewResponse = await request.get(`${endpoint}/clauses/${selectedClause.id}/reviews`);
  expect(reviewResponse.status()).toBe(200);
  const review = await reviewResponse.json();
  expect(review.review_status).toBe("reviewed");
  expect(review.history.length).toBe(1);
  expect(review.corrections.heading).toBe("Reviewed payment terms");
  expect(review.corrections.corrected_text).toContain("calendar days");

  const afterReview = await request.get(`${endpoint}/clauses`);
  const persisted = (await afterReview.json()).current_analysis.clauses.find(
    (item: { id: number }) => item.id === selectedClause.id,
  );
  expect(persisted.text).toBe(selectedClause.text);
  expect(persisted.source_spans).toEqual(selectedClause.source_spans);
});

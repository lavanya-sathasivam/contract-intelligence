import { expect, test } from "@playwright/test";

test("loads the contract dashboard", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    if (route.request().method() !== "GET") {
      await route.abort();
      return;
    }

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: "[]",
    });
  });

  const response = await page.goto("/");

  expect(response?.status()).toBe(200);
  await expect(page.getByRole("main")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Contracts", exact: true }),
  ).toBeVisible();
});

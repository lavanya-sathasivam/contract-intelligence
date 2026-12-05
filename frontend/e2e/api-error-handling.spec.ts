import { expect, test } from "@playwright/test";

const createdAt = "2026-12-05T00:00:00Z";

test("client list and creation failures show errors and recover on retry", async ({
  page,
}) => {
  const responses: { method: string; path: string; status: number }[] = [];
  let failList = true;
  let failCreate = true;
  const clientName = "Recovered Client";

  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.pathname === "/api/clients") {
      responses.push({
        method: response.request().method(),
        path: url.pathname,
        status: response.status(),
      });
    }
  });

  await page.route("**/api/clients", async (route) => {
    if (route.request().method() === "GET") {
      if (failList) {
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Client service unavailable." }),
        });
      } else {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: "[]",
        });
      }
      return;
    }

    if (route.request().method() === "POST") {
      if (failCreate) {
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Client creation unavailable." }),
        });
      } else {
        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify({
            id: 501,
            name: clientName,
            created_at: createdAt,
            updated_at: createdAt,
          }),
        });
      }
      return;
    }

    await route.fulfill({ status: 405 });
  });

  await page.goto("/clients");
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Clients could not be loaded:",
    }),
  ).toContainText(
    "Clients could not be loaded: Client service unavailable.",
  );
  const clientList = page.locator(
    'section[aria-labelledby="client-list-heading"]',
  );
  await expect(clientList).toHaveAttribute("aria-busy", "false");

  failList = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("No clients yet", { exact: true })).toBeVisible();
  await expect(clientList).toHaveAttribute("aria-busy", "false");

  await page.getByLabel("Client name *").fill(clientName);
  await page.getByRole("button", { name: "Create client" }).click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Client could not be created:",
    }),
  ).toContainText(
    "Client could not be created: Client creation unavailable.",
  );
  await expect(page.getByRole("status")).toHaveCount(0);
  await expect(page.getByText(clientName, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Create client" })).toBeEnabled();

  failCreate = false;
  await page.getByRole("button", { name: "Create client" }).click();
  await expect(page.getByRole("status")).toHaveText(`${clientName} was created.`);
  await expect(page.getByText(clientName, { exact: true })).toBeVisible();
  expect(responses.map(({ method, status }) => [method, status])).toEqual([
    ["GET", 503],
    ["GET", 200],
    ["POST", 503],
    ["POST", 201],
  ]);
});

test("category list and creation failures show errors and recover on retry", async ({
  page,
}) => {
  const responses: { method: string; status: number }[] = [];
  let failList = true;
  let failCreate = true;
  const categoryName = "Recovered Category";

  page.on("response", (response) => {
    if (new URL(response.url()).pathname === "/api/categories") {
      responses.push({
        method: response.request().method(),
        status: response.status(),
      });
    }
  });

  await page.route("**/api/categories", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: failList ? 503 : 200,
        contentType: "application/json",
        body: JSON.stringify(
          failList
            ? { detail: "Category service unavailable." }
            : [],
        ),
      });
      return;
    }

    if (route.request().method() === "POST") {
      await route.fulfill({
        status: failCreate ? 503 : 201,
        contentType: "application/json",
        body: JSON.stringify(
          failCreate
            ? { detail: "Category creation unavailable." }
            : { id: 502, name: categoryName, created_at: createdAt },
        ),
      });
      return;
    }

    await route.fulfill({ status: 405 });
  });

  await page.goto("/categories");
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Categories could not be loaded:",
    }),
  ).toContainText(
    "Categories could not be loaded: Category service unavailable.",
  );
  const categoryList = page.locator(
    'section[aria-labelledby="category-list-heading"]',
  );
  await expect(categoryList).toHaveAttribute("aria-busy", "false");

  failList = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("No categories yet", { exact: true })).toBeVisible();
  await expect(categoryList).toHaveAttribute("aria-busy", "false");

  await page.getByLabel("Category name *").fill(categoryName);
  await page.getByRole("button", { name: "Create category" }).click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Category could not be saved:",
    }),
  ).toContainText(
    "Category could not be saved: Category creation unavailable.",
  );
  await expect(page.getByRole("status")).toHaveCount(0);
  await expect(page.getByText(categoryName, { exact: true })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Create category" }),
  ).toBeEnabled();

  failCreate = false;
  await page.getByRole("button", { name: "Create category" }).click();
  await expect(page.getByRole("status")).toHaveText(
    `${categoryName} was created.`,
  );
  await expect(page.getByText(categoryName, { exact: true })).toBeVisible();
  expect(responses.map(({ method, status }) => [method, status])).toEqual([
    ["GET", 503],
    ["GET", 200],
    ["POST", 503],
    ["POST", 201],
  ]);
});

test("tag list, creation, and assignment failures communicate errors and recover", async ({
  page,
}) => {
  const responses: { method: string; path: string; status: number }[] = [];
  let failList = true;
  let failCreate = true;
  let failAssignment = true;
  let failRemoval = true;
  const tag = {
    id: 503,
    name: "Recovered Tag",
    created_at: createdAt,
  };
  const contract = {
    id: 504,
    title: "Error Handling Contract",
    client_id: null,
    client: null,
    effective_date: null,
    expiration_date: null,
    status: "Draft" as const,
    category_id: null,
    category: null,
    tags: [] as typeof tag[],
    version_count: 1,
    created_at: createdAt,
    updated_at: createdAt,
  };

  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.pathname.startsWith("/api/tags") || url.pathname.startsWith("/api/contracts")) {
      responses.push({
        method: response.request().method(),
        path: url.pathname,
        status: response.status(),
      });
    }
  });

  await page.route("**/api/tags", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: failList ? 503 : 200,
        contentType: "application/json",
        body: JSON.stringify(
          failList ? { detail: "Tag service unavailable." } : [],
        ),
      });
      return;
    }

    if (route.request().method() === "POST") {
      await route.fulfill({
        status: failCreate ? 503 : 201,
        contentType: "application/json",
        body: JSON.stringify(
          failCreate ? { detail: "Tag creation unavailable." } : tag,
        ),
      });
      return;
    }

    await route.fulfill({ status: 405 });
  });

  await page.route("**/api/contracts", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([contract]),
      });
      return;
    }
    await route.fulfill({ status: 405 });
  });

  await page.route("**/api/contracts/504/tags", async (route) => {
    const tagIds = route.request().postDataJSON().tag_ids as number[];
    const isRemoval = tagIds.length === 0;
    const shouldFail = isRemoval ? failRemoval : failAssignment;
    if (shouldFail) {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Tag assignment unavailable." }),
      });
      return;
    }

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ...contract,
        tags: tagIds.includes(tag.id) ? [tag] : [],
      }),
    });
  });

  await page.goto("/tags");
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Tags could not be loaded:",
    }),
  ).toContainText(
    "Tags could not be loaded: Tag service unavailable.",
  );
  const tagList = page.locator('section[aria-labelledby="tag-list-heading"]');
  await expect(tagList).toHaveAttribute("aria-busy", "false");

  failList = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("No tags yet", { exact: true })).toBeVisible();
  await expect(tagList).toHaveAttribute("aria-busy", "false");
  await expect(
    page.getByRole("combobox", { name: "Contract", exact: true }),
  ).toBeVisible();

  await page.getByLabel("Tag name *").fill(tag.name);
  await page.getByRole("button", { name: "Create tag" }).click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Tag could not be created:",
    }),
  ).toContainText(
    "Tag could not be created: Tag creation unavailable.",
  );
  await expect(page.getByRole("status")).toHaveCount(0);
  await expect(page.getByText(tag.name, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Create tag" })).toBeEnabled();

  failCreate = false;
  await page.getByRole("button", { name: "Create tag" }).click();
  await expect(page.getByRole("status")).toHaveText(`${tag.name} was created.`);
  await expect(page.getByText(tag.name, { exact: true })).toBeVisible();

  await page
    .getByRole("combobox", { name: "Contract", exact: true })
    .selectOption("504");
  const checkbox = page.getByRole("checkbox", { name: tag.name });
  await checkbox.check({ force: true });
  await page.getByRole("button", { name: "Save tag assignments" }).click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Tags could not be updated:",
    }),
  ).toContainText(
    "Tags could not be updated: Tag assignment unavailable.",
  );
  await expect(
    page.getByRole("status").filter({
      hasText: "Tags for Error Handling Contract were updated successfully.",
    }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Save tag assignments" }),
  ).toBeEnabled();

  failAssignment = false;
  await page.getByRole("button", { name: "Save tag assignments" }).click();
  await expect(
    page.getByRole("status").filter({
      hasText: "Tags for Error Handling Contract were updated successfully.",
    }),
  ).toBeVisible();
  await expect(checkbox).toBeChecked();

  await checkbox.uncheck({ force: true });
  await page.getByRole("button", { name: "Save tag assignments" }).click();
  await expect(
    page.locator('[role="alert"]').filter({
      hasText: "Tags could not be updated:",
    }),
  ).toContainText(
    "Tags could not be updated: Tag assignment unavailable.",
  );
  await expect(
    page.getByRole("status").filter({
      hasText: "Tags for Error Handling Contract were updated successfully.",
    }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Save tag assignments" }),
  ).toBeEnabled();

  failRemoval = false;
  await page.getByRole("button", { name: "Save tag assignments" }).click();
  await expect(
    page.getByRole("status").filter({
      hasText: "Tags for Error Handling Contract were updated successfully.",
    }),
  ).toBeVisible();
  await expect(checkbox).not.toBeChecked();

  expect(responses).toContainEqual({
    method: "GET",
    path: "/api/tags",
    status: 503,
  });
  expect(responses).toContainEqual({
    method: "POST",
    path: "/api/tags",
    status: 503,
  });
  expect(
    responses
      .filter(({ method, path }) => method === "GET" && path === "/api/tags")
      .map(({ status }) => status),
  ).toEqual([503, 200]);
  expect(
    responses
      .filter(({ method, path }) => method === "POST" && path === "/api/tags")
      .map(({ status }) => status),
  ).toEqual([503, 201]);
  expect(
    responses.filter(
      ({ method, path }) =>
        method === "PUT" && path === "/api/contracts/504/tags",
    ).map(({ status }) => status),
  ).toEqual([503, 200, 503, 200]);
});

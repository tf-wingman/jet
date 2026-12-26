import { expect, test } from "@playwright/test";

test("filters and disables an assignment without losing its session scope", async ({
  page,
}) => {
  let items = [
    {
      tool: { kind: "lane", name: "chrome_01" },
      sessions: ["one"],
      enabled: true,
    },
  ];
  await page.route("**/api/v1/**", (route) => {
    if (!route.request().url().endsWith("/tools"))
      return route.fulfill({ json: { items: [] } });
    if (route.request().method() === "PUT") {
      expect(route.request().postDataJSON().revision).toBe(2);
      items = route.request().postDataJSON().items;
    }
    return route.fulfill({ json: { items, version: 1, revision: 2 } });
  });
  await page.goto("./connections");
  await page.getByRole("link", { name: "Tools" }).click();
  await expect(page.getByText("1 session", { exact: true })).toBeVisible();
  await page.getByLabel("Filter tools").fill("skill");
  await expect(page.getByText("No matching tools.")).toBeVisible();
  await page.getByLabel("Filter tools").clear();
  await page.getByRole("switch", { name: "Enable chrome_01" }).click();
  await expect(page.getByText("Disabled", { exact: true })).toBeVisible();
  expect(items[0]).toMatchObject({ enabled: false, sessions: ["one"] });
  await page.getByRole("button", { name: "Edit chrome_01" }).click();
  await page.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Confirm removal" }).click();
  await expect(page.getByText(/Your library is empty/)).toBeVisible();
  expect(items).toHaveLength(0);
});

import { expect, test } from "@playwright/test";

const targets = [
  {
    id: "one",
    alias: "alpha",
    label: "Alpha",
    provider: "codex",
    account: "dev",
    hostname: "alpha",
    version: "0.177.3",
    port: 49374,
  },
  {
    id: "two",
    alias: "beta",
    label: "Beta",
    provider: "opencode",
    account: "dev",
    hostname: "beta",
    version: "2.5.0",
    port: 49374,
  },
];
const nativeId = "ses_same";
const summary = (target: string) => ({
  id: nativeId,
  target,
  title: "Shared title",
  workspace: "/workspace",
  activity: null,
  updated: null,
  archived: false,
});

test("isolates identical native IDs, drafts, and writes between SSH sources", async ({
  page,
}) => {
  const sends: { target: string; text: string }[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const [, , , resource, target, threads, id, action] = path.split("/");
    if (resource === "clusters" && !target)
      return route.fulfill({
        json: {
          items: [{ id: "cluster", label: "Fleet", provider: "wingman" }],
        },
      });
    if (resource === "clusters" && path.endsWith("/instances"))
      return route.fulfill({
        json: {
          items: [
            {
              id: "managed-id",
              label: "Managed thread",
              workspace: "/cluster",
              node: { id: "cluster-node", label: "Cluster node" },
            },
          ],
        },
      });
    if (resource === "targets" && !target)
      return route.fulfill({ json: { items: targets } });
    if (threads === "threads" && !id)
      return route.fulfill({
        json: { items: [summary(target)], next_cursor: null },
      });
    if (action === "activity")
      return route.fulfill({
        json: { state: "idle", reply: "", decisions: [] },
      });
    if (action === "turns") {
      sends.push({ target, text: route.request().postDataJSON().text });
      return route.fulfill({ json: { state: "completed" } });
    }
    if (resource === "operations")
      return route.fulfill({ json: { state: "completed" } });
    return route.fulfill({
      json: {
        thread: summary(target),
        items: [
          { id: "message", text: `History from ${target}`, role: "assistant" },
        ],
        next_cursor: null,
      },
    });
  });
  await page.goto("./");
  await expect(
    page.getByRole("link", { name: /Managed thread/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "New thread", exact: true }).click();
  await expect(
    page.getByRole("option", { name: "Fleet · Wingman" }).last(),
  ).toBeAttached();
  await expect(
    page.getByRole("option", { name: "Alpha · Codex" }).last(),
  ).toBeAttached();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  const row = (name: string) =>
    page
      .getByRole("region", { name, exact: true })
      .getByRole("link", { name: /Shared title/ });
  await row("Alpha").click();
  await expect(page.getByText("History from one")).toBeVisible();
  await page.getByRole("textbox", { name: "Message" }).fill("One draft");
  await row("Beta").click();
  await expect(page.getByText("History from two")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue("");
  await page.getByRole("textbox", { name: "Message" }).fill("Send to Beta");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect
    .poll(() => sends)
    .toEqual([{ target: "two", text: "Send to Beta" }]);
  await row("Alpha").click();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue(
    "One draft",
  );
});

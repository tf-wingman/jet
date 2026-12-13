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
  const sends: { target: string; text: string; filenames: string[] }[] = [];
  const uploads: string[] = [];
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
      const payload = route.request().postDataJSON() as {
        text: string;
        attachments: { filename: string }[];
      };
      sends.push({ target, text: payload.text, filenames: payload.attachments.map((file) => file.filename) });
      return route.fulfill({ json: { state: "completed" } });
    }
    if (action === "files") {
      uploads.push(target);
      return route.fulfill({ json: {} });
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
  await page.locator('input[type="file"]').setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("target-scoped attachment"),
  });
  await expect(page.getByRole("button", { name: "Remove notes.txt" })).toBeVisible();
  await page.getByRole("textbox", { name: "Message" }).fill("Send to Beta");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect
    .poll(() => sends)
    .toEqual([{ target: "two", text: "Send to Beta", filenames: ["notes.txt"] }]);
  expect(uploads).toEqual(["two"]);
  await row("Alpha").click();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue(
    "One draft",
  );
  await page.goto("./");
  await expect(page.getByText("History from one")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue(
    "One draft",
  );
  await page.goto("./threads/two/ses_same");
  await expect(page.getByText("History from two")).toBeVisible();
});

test("imports an old browser draft into the verified cluster without replaying it", async ({
  page,
}) => {
  const endpoint = "https://legacy.example/api/v1";
  const thread = "018fffff-0000-7000-a000-000000000001";
  const saved = JSON.stringify({
    text: "Draft from old installation",
    attachments: [],
  });
  await page.addInitScript(
    ({ endpoint, thread, saved }) => {
      localStorage.setItem("wingman-coding-endpoint", endpoint);
      localStorage.setItem("wingman-coding-theme", "solarized-dark");
      sessionStorage.setItem(
        `wingman-coding-draft:${endpoint}/${thread}`,
        saved,
      );
    },
    { endpoint, thread, saved },
  );
  let writes = 0;
  await page.route("**/api/v1/**", (route) => {
    if (route.request().method() !== "GET") writes++;
    const pathname = new URL(route.request().url()).pathname;
    if (pathname === "/api/v1/clusters") {
      return route.fulfill({
        json: {
          items: [
            {
              id: "cluster",
              label: "Verified source",
              provider: "wingman",
              legacy_endpoints: [endpoint],
            },
          ],
        },
      });
    }
    return route.fulfill({ json: { items: [] } });
  });
  await page.goto("./");
  await page.getByRole("button", { name: "Preferences" }).click();
  await page
    .getByRole("button", {
      name: "Import Wingman browser drafts and preferences",
    })
    .click();
  await expect(page.locator("html")).toHaveAttribute(
    "data-theme",
    "solarized-dark",
  );
  const migrated = await page.evaluate(
    (thread) =>
      sessionStorage.getItem(
        `air-command-draft:${location.origin}/api/v1/clusters/cluster/hangar/${thread}`,
      ),
    thread,
  );
  expect(migrated).toBe(saved);
  const download = page.waitForEvent("download");
  await page.getByRole("button", {
    name: "Export Wingman browser drafts and preferences",
  }).click();
  const file = await download;
  const filename = await file.path();
  expect(filename).toBeTruthy();
  await page.evaluate(() => {
    sessionStorage.clear();
    localStorage.clear();
  });
  await page.getByLabel("Import Wingman browser export").setInputFiles(filename!);
  await expect(page.getByRole("status").filter({ hasText: /Copied 2/ })).toBeVisible();
  const restored = await page.evaluate(
    (thread) => sessionStorage.getItem(
      `air-command-draft:${location.origin}/api/v1/clusters/cluster/hangar/${thread}`,
    ),
    thread,
  );
  expect(restored).toBe(saved);
  expect(writes).toBe(0);
});

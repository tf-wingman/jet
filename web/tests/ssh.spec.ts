import { expect, test } from "@playwright/test";

const targets = [
  {
    id: "one",
    alias: "alpha",
    label: "Alpha",
    provider: "codex",
    connector: { id: "codex", name: "Codex", native_archive: true },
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
    connector: { id: "opencode", name: "OpenCode", native_archive: false },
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
  await page.getByRole("button", { name: "New thread", exact: true }).click();
  await expect(
    page.getByRole("option", { name: "Beta · OpenCode" }).last(),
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


test("connection fields and verification follow the installed connectors", async ({ page }) => {
  const tools = [
    { id: "plain", name: "Simple tool", default_port: null, password_required: false },
    { id: "custom", name: "Custom tool", default_port: 4111, password_required: true },
  ];
  const requests: unknown[] = [];
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/connectors")) return route.fulfill({ json: { items: tools } });
    if (route.request().method() === "POST") {
      requests.push(route.request().postDataJSON());
      return route.fulfill({ json: { ...targets[0], provider: "custom", connector: tools[1] } });
    }
    return route.fulfill({ json: { items: [] } });
  });
  await page.goto("./");
  await page.getByRole("button", { name: "Add SSH connection" }).click();
  await page.getByLabel("SSH host or alias").fill("alpha");
  await expect(page.getByLabel(/password file/)).toHaveCount(0);
  await page.getByLabel("Coding tool").selectOption("custom");
  await expect(page.getByLabel("Custom tool port on host")).toHaveValue("4111");
  await page.getByLabel(/password file/).fill("/local/secret");
  await page.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByRole("status")).toContainText("Custom tool");
  await page.getByRole("button", { name: "Save connection" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const expected = { alias: "alpha", label: "alpha", provider: "custom", port: 4111, password_file: "/local/secret" };
  expect(requests).toEqual([expected, expected]);
});

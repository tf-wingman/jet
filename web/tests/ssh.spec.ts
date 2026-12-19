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
  await page.getByRole("button", { name: "Add host" }).click();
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

test("renders styled history and unfinished code in live replies", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const code = '// Select the fastest route\nexport function route(name: string) {\n  return { name, delay: 42, mode: "direct" };\n}\n';
  const markdown = [
    "## Route selection",
    "The **fastest route** is *direct*. Update `route.ts` and check the [reference](https://example.org).",
    "1. Choose a **destination**.\n2. Configure the `delay` in milliseconds.",
    "```ts\n" + code + "```",
    "> **Tip** · The default keeps your workspace *local*.",
    "| Route | Status |\n|---|---|\n| Local | **Ready** |",
    "```julia\nfunction square(x)\n  x^2\nend\n```",
    "```r\ntotal <- c(1, 2)\n```",
    "```zig\npub fn main() void {}\n```",
    "```prolog\n% facts\nchild(X) :- parent(Y,X).\n```",
    "```unknown\n<script>bad()</script>\n```",
  ].join("\n\n");
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/targets")) return route.fulfill({ json: { items: [targets[0]] } });
    if (path.endsWith("/threads")) return route.fulfill({ json: { items: [summary("one")], next_cursor: null } });
    if (path.endsWith("/activity")) return route.fulfill({ json: { state: "running", reply: "**Live**\n\n```python\nprint(123)", decisions: [] } });
    return route.fulfill({ json: {
      thread: summary("one"),
      items: [
        { id: "prompt", text: "**literal**", role: "user" },
        { id: "reply", text: markdown, role: "assistant" },
      ],
      next_cursor: null,
    } });
  });
  await page.goto("./threads/one/ses_same");
  await expect(page.getByText("**literal**")).toBeVisible();
  const reply = page.locator('[data-role="reply"] .coding-markdown');
  await expect(reply.locator("h2")).toHaveText("Route selection");
  await expect(reply.locator("em").first()).toHaveCSS("font-style", "italic");
  await expect(reply.locator("pre").last()).toHaveText("<script>bad()</script>");
  await expect(page.getByLabel("Live reply").locator(".hljs-number")).toHaveText("123");
  await expect(reply.locator(".hljs-number").first()).toHaveText("42");
  for (const language of ["julia", "r", "zig", "prolog"]) {
    const block = reply.locator(".reply-code").filter({ has: page.getByText(language, { exact: true }) });
    await expect(block.locator('pre [class^="hljs-"]').first()).toBeVisible();
  }
  for (const theme of ["material", "monokai", "solarized"]) {
    for (const shade of ["dark", "light"]) {
      await page.evaluate((value) => document.documentElement.dataset.theme = value, theme + "-" + shade);
      const colors = await reply.evaluate((element) =>
        ["p", "strong", "em", "p code", ".hljs-number", ".hljs-string", ".hljs-keyword"].map(
          (selector) => getComputedStyle(element.querySelector(selector)!).color,
        ),
      );
      expect(new Set(colors).size).toBe(colors.length);
    }
  }
  await reply.getByRole("button", { name: "Copy" }).first().click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(code);
});

test("adding a local host opens its directory and loads every thread page", async ({ page }) => {
  const local = { ...targets[0], alias: "localhost", label: "Local", transport: "local" };
  const requests: unknown[] = [];
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/connectors"))
      return route.fulfill({ json: { items: [{ ...local.connector, default_port: null, password_required: false }] } });
    if (route.request().method() === "POST") {
      requests.push(route.request().postDataJSON());
      return route.fulfill({ json: local });
    }
    if (url.pathname.endsWith("/targets")) return route.fulfill({ json: { items: [targets[1]] } });
    if (url.pathname.endsWith("/one/threads")) {
      const next = url.searchParams.get("cursor");
      return route.fulfill({ json: {
        items: [{ ...summary("one"), id: next || "first", title: next ? "Second page" : "First page" }],
        next_cursor: next ? null : "two",
      } });
    }
    return route.fulfill({ json: { items: [], next_cursor: null } });
  });
  await page.goto("./");
  await page.getByRole("button", { name: "Connect host" }).click();
  await page.getByRole("button", { name: "Local" }).click();
  await expect(page.getByLabel("SSH host or alias")).toHaveCount(0);
  await page.getByRole("button", { name: "Test connection" }).click();
  await page.getByRole("button", { name: "Save connection" }).click();
  await expect(page).toHaveURL(/\/connections$/);
  expect(requests).toHaveLength(2);
  for (const request of requests) expect(request).toMatchObject({ transport: "local", provider: "codex" });
  const host = page.getByRole("region", { name: "Local", exact: true });
  await expect(host.getByRole("link")).toHaveText(["First page", "Second page"]);
  await expect(page.getByRole("region", { name: "Beta" })).toContainText("No threads yet");
  await page.setViewportSize({ width: 390, height: 790 });
  await page.getByRole("button", { name: "Open sidebar" }).click();
  await host.getByRole("button", { name: /New thread/ }).click();
  await expect(page.getByLabel("Destination")).toHaveValue("one");
});

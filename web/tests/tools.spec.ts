import { expect, test } from "@playwright/test";
import type { Assignment } from "../src/tools/types";

const target = {
  id: "one",
  session_id: "session-1",
  provider: "codex",
  connector: { name: "Codex" },
  account: "dev",
  hostname: "atlas",
  transport: "local",
  direct: true,
};

async function tools(page: import("@playwright/test").Page) {
  const items: Assignment[] = [];
  let revision = 2;
  await page.route("**/api/v1/**", (route) => {
    const request = route.request();
    if (request.url().endsWith("/targets"))
      return route.fulfill({
        json: {
          items: [
            target,
            {
              ...target,
              id: "other",
              account: "visitor",
              transport: "paired",
              direct: false,
            },
          ],
        },
      });
    if (request.method() === "PUT") {
      revision++;
      items.splice(0, items.length, ...request.postDataJSON().items);
    }
    return route.fulfill({ json: { items, version: 1, revision } });
  });
  await page.goto("./panels/tools");
  return items;
}

test("corrects invalid tool and credential names before sending a definition", async ({
  page,
}) => {
  const items = await tools(page);
  await page.getByRole("button", { name: "Add tool" }).click();
  await page.getByLabel("Tool type").selectOption("mcp");
  const save = page.getByRole("button", { name: "Save tool" });
  const name = page.getByLabel("Name", { exact: true });
  await name.fill("Needs Lowercase");
  await page.getByLabel(/Executable/).fill("docs");
  await save.click();
  await expect(page.getByRole("alert")).toContainText("Tool name must start");
  await name.fill("docs");
  const bindings = page.getByLabel(/Credential bindings/);
  await bindings.fill("TOKEN=Private!");
  await save.click();
  await expect(page.getByRole("alert")).toContainText(
    "Credential name must start",
  );
  expect(items).toHaveLength(0);
  await bindings.fill("TOKEN=docs-key");
  await save.click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(items).toHaveLength(1);
});

test("edits command arguments and switches MCP transport without leaking stale fields", async ({
  page,
}) => {
  const items = await tools(page);
  await page.getByRole("button", { name: "Add tool" }).click();
  await page.getByLabel("Tool type").selectOption("mcp");
  await page.getByLabel("Name", { exact: true }).fill("docs");
  await page.getByLabel(/Executable/).fill("npx");
  await page.getByLabel("Arguments").fill("-y\nserver\ntwo words");
  await page.getByLabel(/Credential bindings/).fill("KEY=docs-key");
  await page.getByRole("button", { name: "Save tool" }).click();
  await page.getByRole("button", { name: "Edit docs" }).click();
  expect(items[0].tool).toMatchObject({
    argv: ["npx", "-y", "server", "two words"],
    env: { KEY: "docs-key" },
    approval: "ask",
  });
  await page.getByLabel("Transport").selectOption("http");
  await page.getByLabel("Endpoint").fill("https://example.org/mcp");
  await page.getByLabel(/Bearer credential/).fill("docs-key");
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(items[0].tool).toMatchObject({
    argv: [],
    env: {},
    token: "docs-key",
    url: "https://example.org/mcp",
  });
});

test("keeps the draft for review after a concurrent library change and reloads on cancel", async ({
  page,
}) => {
  let revision = 2;
  await page.route("**/api/v1/**", (route) => {
    const request = route.request();
    if (!request.url().endsWith("/tools"))
      return route.fulfill({ json: { items: [] } });
    if (request.method() === "PUT") {
      expect(request.postDataJSON().revision).toBe(2);
      revision++;
      return route.fulfill({
        status: 409,
        json: { message: "Tools changed elsewhere." },
      });
    }
    const name = revision === 2 ? "chrome_01" : "chrome_03";
    return route.fulfill({
      json: {
        version: 1,
        revision,
        items: [{ enabled: true, sessions: [], tool: { kind: "lane", name } }],
      },
    });
  });
  await page.goto("./panels/tools");
  await page.getByRole("button", { name: "Edit chrome_01" }).click();
  await page.getByLabel("Browser lane").selectOption("chrome_02");
  const save = page.getByRole("button", { name: "Save tool" });
  await save.click();
  await expect(page.getByRole("alert")).toContainText(
    "Tools changed elsewhere.",
  );
  await expect(page.getByLabel("Browser lane")).toHaveValue("chrome_02");
  await expect(save).toBeDisabled();
  await page.getByRole("button", { name: "Cancel and reload" }).click();
  await expect(
    page.getByRole("button", { name: "Edit chrome_03" }),
  ).toBeVisible();
});

test("syncs changed accounts together and retries the failed host", async ({
  page,
}) => {
  let attempts = 0;
  await page.route("**/api/v1/tools", (route) =>
    route.fulfill({ json: { items: [], version: 1, revision: 3 } }),
  );
  await page.route("**/api/v1/tools/pending", (route) =>
    route.fulfill({
      json: { profiles: ["local", "ssh"].slice(attempts) },
    }),
  );
  await page.route("**/api/v1/tools/sync", (route) => {
    expect(route.request().method()).toBe("POST");
    attempts++;
    return route.fulfill({
      json: {
        profiles: [{ id: "ssh", label: "dev@remote", synced: attempts === 2 }],
      },
    });
  });
  await page.goto("./panels/tools");
  await expect(page.getByText("2 profiles changed")).toBeVisible();
  const sync = page.getByRole("button", { name: "Sync changes" });
  await sync.click();
  await expect(page.getByRole("alert")).toContainText("dev@remote");
  await expect(page.getByText("1 profile changed")).toBeVisible();
  await sync.click();
  await expect(page.getByText("Changes synced.")).toBeVisible();
  await expect(sync).toHaveCount(0);
});

test("checks the selected profile and displays its opt-in launcher after sync", async ({
  page,
}) => {
  await tools(page);
  await page.route("**/api/v1/tools/one/*", (route) => {
    const sync = route.request().method() === "POST";
    if (sync) expect(route.request().url()).toMatch(/\/sync$/);
    return route.fulfill({
      json: {
        current: sync,
        launcher: sync ? "python3 launch.py" : null,
        assigned: ["docs"],
        missing: ["docs-key"],
        credentials: [],
      },
    });
  });
  await page.getByRole("button", { name: "Sessions", exact: true }).click();
  await expect(page.getByText("Changes to sync")).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("docs-key");
  await page.getByRole("button", { name: "Sync profile" }).click();
  await expect(page.getByText("Profile synced")).toBeVisible();
  await expect(page.getByLabel(/Optional CLI launcher/)).toHaveValue(
    "python3 launch.py",
  );
});

test("saves and deletes a write-only credential for the current host", async ({
  page,
}) => {
  await tools(page);
  let credentials: string[] = [];
  await page.route("**/api/v1/tools/one/**", (route) => {
    const request = route.request();
    if (request.method() === "PUT") {
      expect(request.url()).toMatch(/credentials\/key$/);
      expect(request.postDataJSON()).toEqual({ value: "private value" });
      credentials = ["key"];
    } else if (request.method() === "DELETE") credentials = [];
    return route.fulfill({
      json: { current: true, assigned: [], missing: [], credentials },
    });
  });
  await page.getByRole("button", { name: "Sessions" }).click();
  await page.getByRole("button", { name: "Add credential" }).click();
  await page.getByLabel("Credential name").fill("key");
  await page.getByLabel("Secret value").fill("private value");
  await page.getByRole("button", { name: "Save credential" }).click();
  await expect(page.getByText("key", { exact: true })).toBeVisible();
  expect(
    await page.evaluate(
      () => JSON.stringify(localStorage) + JSON.stringify(sessionStorage),
    ),
  ).not.toContain("private value");
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete credential" }).click();
  await expect(page.getByText(/No credentials/)).toBeVisible();
});

test("manages shared lanes per session and checks claims on demand", async ({
  page,
}) => {
  const items = await tools(page);
  let checks = 0;
  await page.route("**/api/v1/tools/one/status", (route) =>
    route.fulfill({
      json: { current: true, assigned: [], missing: [], credentials: [] },
    }),
  );
  await page.route("**/api/v1/tools/one/lanes", (route) => {
    checks++;
    return route.fulfill({
      json: {
        helper: true,
        chromium: true,
        npx: true,
        claims: { chrome_04: { sessions: 2, tabs: 3, exclusive: false } },
      },
    });
  });
  await page.getByRole("button", { name: "Sessions", exact: true }).click();
  await page.getByText("Browser lanes", { exact: true }).click();
  const lane = (name: string) => page.getByRole("checkbox", { name });
  await expect(lane("Vault")).not.toBeChecked();
  await expect(lane("Isolated")).not.toBeChecked();
  await lane("Chrome 04").check();
  await lane("Chrome 09").check();
  expect(checks).toBe(0);
  await page.getByRole("button", { name: "Save lanes" }).click();
  await expect
    .poll(() => items.map((i) => i.tool.name))
    .toEqual(["chrome_04", "chrome_09"]);
  expect(items[0].sessions).toEqual(["session-1"]);
  await page.getByRole("button", { name: "Check lanes" }).click();
  await expect(page.getByText("2 registered · 3 tabs claimed")).toBeVisible();
  expect(checks).toBe(1);
});

test("reads inventory only when requested", async ({ page }) => {
  const items = await tools(page);
  let reads = 0;
  await page.route("**/api/v1/tools/one/*", (route) => {
    if (route.request().url().endsWith("/inventory")) {
      reads++;
      return route.fulfill({
        json: {
          items: [
            { kind: "lane", name: "chrome_02", enabled: true },
            { kind: "provider", name: "docs@personal", enabled: true },
            { kind: "provider", name: "local.js", enabled: true, local: true },
          ],
          lane_helper: true,
        },
      });
    }
    return route.fulfill({
      json: { current: true, assigned: [], missing: [], credentials: [] },
    });
  });
  await page.getByRole("button", { name: "Sessions" }).click();
  await expect(page.getByText("No profile yet")).toBeVisible();
  expect(reads).toBe(0);
  await page.getByRole("button", { name: "Discover tools" }).click();
  await expect(page.getByText("chrome_02")).toBeVisible();
  expect(reads).toBe(1);
  await expect(page.getByText("Local plugin script")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Manage local.js in Jet" }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "Manage docs@personal in Jet" })
    .click();
  expect(items).toHaveLength(0);
  await page.getByLabel("Activation").selectOption("off");
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect
    .poll(() => items[0])
    .toMatchObject({
      tool: { provider: "codex", identifier: "docs@personal", active: false },
      sessions: ["session-1"],
    });
});

test("uses discovered server names and lanes without copying provider secrets", async ({
  page,
}) => {
  const items = await tools(page);
  await page.route("**/api/v1/tools/one/*", (route) =>
    route.fulfill({
      json: route.request().url().endsWith("/inventory")
        ? {
            items: [
              { kind: "lane", name: "chrome_01", enabled: true },
              { kind: "mcp", name: "devDocs", enabled: true },
            ],
          }
        : { current: true, assigned: [], missing: [], credentials: [] },
    }),
  );
  await page.getByRole("button", { name: "Sessions" }).click();
  await page.getByRole("button", { name: "Discover tools" }).click();
  await page.getByRole("button", { name: "Set up devDocs in Jet" }).click();
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue(
    "dev-docs",
  );
  await expect(page.getByLabel(/Executable/)).toHaveValue("");
  await expect(page.getByLabel(/Credential bindings/)).toHaveValue("");
  await page.getByRole("button", { name: "Cancel" }).click();
  const lane = page.getByRole("button", { name: "Set up chrome_01 in Jet" });
  await lane.click();
  await expect(
    page.getByRole("combobox", { name: /^Browser lane/ }),
  ).toHaveValue("chrome_01");
  expect(items).toHaveLength(0);
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect
    .poll(() => items[0])
    .toMatchObject({
      tool: { kind: "lane", name: "chrome_01" },
      sessions: ["session-1"],
    });
  await lane.click();
  await expect(page.getByRole("dialog")).toContainText("Edit chrome_01");
});

test("reads only the selected host skill and asks before saving a Jet copy", async ({
  page,
}) => {
  const items = await tools(page);
  let reads = 0;
  await page.route("**/api/v1/tools/one/status", (route) =>
    route.fulfill({
      json: { current: true, assigned: [], missing: [], credentials: [] },
    }),
  );
  await page.route("**/api/v1/tools/one/inventory", (route) =>
    route.fulfill({
      json: { items: [{ kind: "skill", name: "checks", enabled: true }] },
    }),
  );
  await page.route("**/api/v1/tools/one/inventory/skills/checks", (route) => {
    reads++;
    return route.fulfill({
      json: {
        content:
          "---\nname: checks\ndescription: Run checks\n---\nVerify changes.",
      },
    });
  });
  await page.getByRole("button", { name: "Sessions" }).click();
  await page.getByRole("button", { name: "Discover tools" }).click();
  const review = page.getByRole("button", {
    name: "Review checks skill in Jet",
  });
  await expect(review).toBeVisible();
  expect(reads).toBe(0);
  await review.click();
  await expect(page.getByLabel("Instructions")).toHaveValue("Verify changes.");
  await expect(page.getByRole("dialog").getByRole("checkbox")).toBeChecked();
  await page.getByRole("button", { name: "Cancel" }).click();
  expect(items).toHaveLength(0);
  await review.click();
  await page.getByLabel("Name", { exact: true }).fill("checks-copy");
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect
    .poll(() => items[0])
    .toMatchObject({
      tool: { kind: "skill", name: "checks-copy", body: "Verify changes." },
      sessions: ["session-1"],
    });
});

test("reviews a portable SKILL.md in the editor before assigning it", async ({
  page,
}) => {
  const items = await tools(page);
  await page.getByRole("button", { name: "Add tool" }).click();
  const upload = (source: string) =>
    page.getByLabel(/Load SKILL.md/).setInputFiles({
      name: "SKILL.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(source),
    });
  await upload("missing header");
  await expect(page.getByRole("alert")).toContainText("YAML");
  await upload(
    "---\nname: release\ndescription: >-\n  Review a\n  release\nextra: ignored\n---\n\n# Review",
  );
  await expect(page.getByRole("textbox", { name: "Instructions" })).toHaveValue(
    "# Review",
  );
  expect(items).toHaveLength(0);
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect
    .poll(() => items[0])
    .toEqual({
      tool: {
        kind: "skill",
        name: "release",
        description: "Review a release",
        body: "# Review",
      },
      enabled: true,
      sessions: [],
    });
});

test("reviews a Jet plugin manifest before installation", async ({ page }) => {
  const items = await tools(page);
  await page.getByRole("button", { name: "Add tool" }).click();
  await page.getByLabel("Tool type").selectOption("plugin");
  await page.getByLabel(/Plugin manifest/).fill('{"kind":"mcp"}');
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(page.getByRole("alert")).toContainText("version 1");
  await page.getByLabel(/Plugin manifest/).clear();
  await page.getByRole("button", { name: "Use example manifest" }).click();
  expect(items).toHaveLength(0);
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(
    page.getByRole("switch", { name: "Enable review-kit" }),
  ).toBeVisible();
  expect(items[0].tool).toMatchObject({
    kind: "plugin",
    contributes: [{ kind: "skill" }],
  });
});

test("plugin overrides apply only to sessions of the matching provider", async ({
  page,
}) => {
  const items = await tools(page);
  await page.getByRole("button", { name: "Add tool" }).click();
  await page.getByLabel("Tool type").selectOption("provider");
  const provider = page.getByRole("combobox", { name: "Provider" });
  await provider.selectOption("opencode");
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await provider.selectOption("codex");
  await page.getByLabel("Name", { exact: true }).fill("review");
  await page.getByLabel("Plugin identifier").fill("review@local");
  await page.getByRole("checkbox", { name: /dev@atlas/ }).check();
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(page.getByRole("button", { name: "Edit review" })).toBeVisible();
  expect(items[0].tool).toMatchObject({
    provider: "codex",
    identifier: "review@local",
    active: false,
  });
});

test("adds a scoped skill and requires an explicit browser lane", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 720 });
  const items = await tools(page);
  const add = page.getByRole("button", { name: "Add tool" });
  await add.click();
  const save = page.getByRole("button", { name: "Save tool" });
  await expect(save).toBeInViewport({ ratio: 1 });
  await expect(page.getByLabel("Tool type")).toBeInViewport({ ratio: 1 });
  await page.getByLabel("Name", { exact: true }).fill("docs");
  await page.getByLabel("Description").fill("Review docs");
  await page.getByLabel("Instructions").fill("Check headings");
  await expect(page.getByText(/visitor/)).toHaveCount(0);
  await page.getByRole("checkbox", { name: /dev@atlas/ }).check();
  await expect(save).toBeInViewport({ ratio: 1 });
  await save.click();
  await expect(page.getByRole("switch", { name: "Enable docs" })).toBeVisible();
  expect(items[0].sessions).toEqual(["session-1"]);
  await add.click();
  await page.getByLabel("Tool type").selectOption("lane");
  const lane = page.getByRole("combobox", { name: /Browser lane/ });
  await expect(lane).toHaveValue("");
  await lane.selectOption("chrome_07");
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(
    page.getByRole("switch", { name: "Enable chrome_07" }),
  ).toBeVisible();
  expect(items[1].sessions).toEqual([]);
  expect(await page.evaluate(() => document.body.scrollWidth)).toBe(390);
});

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
  const edit = page.getByRole("button", { name: "Edit chrome_01" });
  await edit.click();
  const old = page.getByRole("checkbox", { name: /Unavailable session/ });
  await expect(old).toBeChecked();
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(old).toHaveCount(0);
  expect(items[0].sessions).toEqual(["one"]);
  await edit.click();
  await old.uncheck();
  await page.getByRole("button", { name: "Save tool" }).click();
  await expect(old).toHaveCount(0);
  expect(items[0].sessions).toEqual([]);
  await page.getByRole("button", { name: "Edit chrome_01" }).click();
  await page.getByRole("button", { name: "Remove" }).click();
  await page.getByRole("button", { name: "Confirm removal" }).click();
  await expect(page.getByText(/Your library is empty/)).toBeVisible();
  expect(items).toHaveLength(0);
});

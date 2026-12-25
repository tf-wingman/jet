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
    page.getByRole("option", { name: "dev@beta:OpenCode" }).last(),
  ).toBeAttached();
  await expect(
    page.getByRole("option", { name: "dev@alpha:Codex" }).last(),
  ).toBeAttached();
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).click();
  const row = (name: string) =>
    page
      .getByRole("region", { name, exact: true })
      .getByRole("link", { name: /Shared title/ });
  await row("dev@alpha:Codex").click();
  await expect(page.getByText("History from one")).toBeVisible();
  await page.getByRole("textbox", { name: "Message" }).fill("One draft");
  await row("dev@beta:OpenCode").click();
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
  await row("dev@alpha:Codex").click();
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


test("keeps sessions distinct on one account and preserves the draft across route switches", async ({ page }) => {
  await page.clock.install();
  let active = "ssh";
  await page.route("**/api/v1/**", route => {
    const url = new URL(route.request().url());
    const json = (json: unknown) => route.fulfill({ json });
    if (url.pathname.endsWith("/targets")) return json({ items: [
      { ...targets[0], transport: "paired", active_route: active },
      { ...targets[1], hostname: "alpha", transport: "local", active_route: "local" },
    ] });
    const thread = summary(url.pathname.split("/")[4]);
    if (url.pathname.endsWith("/threads")) return json({ items: [thread], next_cursor: null });
    if (url.pathname.endsWith("/activity")) return json({ state: "idle", decisions: [], reply: "" });
    return json({ thread, items: [], next_cursor: null });
  });
  await page.goto("./threads/one/ses_same");
  const first = page.getByRole("region", { name: "dev@alpha:Codex" });
  const other = page.getByRole("region", { name: "dev@alpha:OpenCode" });
  await expect(first).toContainText("SSH");
  await expect(other).toContainText("Local");
  const editor = page.getByLabel("Message", { exact: true });
  await editor.fill("Draft in Codex");
  active = "https://relay.example.org";
  await page.clock.fastForward(9000);
  await expect(first).toContainText("Jet Server");
  await expect(editor).toHaveValue("Draft in Codex");
  active = "local";
  await page.clock.fastForward(9000);
  await expect(first).toContainText("Local");
  await expect(first.getByRole("link")).toHaveAttribute("aria-current", "page");
  await expect(editor).toHaveValue("Draft in Codex");
  await other.getByRole("link").click();
  await expect(editor).toHaveValue("");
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
  await page.getByRole("button", { name: "Add session" }).click();
  await page.getByRole("button", { name: "SSH", exact: true }).click();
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
  await page.getByRole("button", { name: "Connect session" }).click();
  await page.getByRole("button", { name: "Local" }).click();
  await expect(page.getByLabel("SSH host or alias")).toHaveCount(0);
  await page.getByRole("button", { name: "Test connection" }).click();
  await page.getByRole("button", { name: "Save connection" }).click();
  await expect(page).toHaveURL(/\/connections$/);
  expect(requests).toHaveLength(2);
  for (const request of requests) expect(request).toMatchObject({ transport: "local", provider: "codex" });
  const host = page.getByRole("region", { name: "dev@alpha:Codex", exact: true });
  await expect(host.getByRole("link")).toHaveText(["First page", "Second page"]);
  await expect(page.getByRole("region", { name: "dev@beta:OpenCode" })).toContainText("No threads yet");
  await page.setViewportSize({ width: 390, height: 790 });
  await page.getByRole("button", { name: "Open sidebar" }).click();
  await host.getByRole("button", { name: /New thread/ }).click();
  await expect(page.getByLabel("Destination")).toHaveValue("one");
});

test("refreshes external threads and waits for a complete directory before replacing a deletion", async ({ page }) => {
  await page.clock.install();
  const old = summary("one");
  const next = { ...old, id: "new", title: "Replacement" };
  const other = { ...old, id: "other", title: "Other project", workspace: "/other" };
  let stage = "initial";
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/targets"))
      return route.fulfill({ json: { items: [targets[0]] } });
    if (url.pathname.endsWith("/threads")) {
      if (stage === "initial")
        return route.fulfill({ json: { items: [old], next_cursor: null } });
      if (!url.searchParams.has("cursor"))
        return route.fulfill({ json: { items: [other], next_cursor: "later" } });
      if (stage === "offline")
        return route.fulfill({ status: 503, json: { detail: "Unavailable" } });
      const items = stage === "deleted" ? [next] : [next, old];
      return route.fulfill({ json: { items, next_cursor: null } });
    }
    if (url.pathname.endsWith("/activity")) {
      if (stage === "offline" || url.pathname.includes(nativeId) && stage === "deleted")
        return route.fulfill({ status: 400, json: { detail: "Coding state unavailable" } });
      return route.fulfill({ json: { state: "idle", reply: "", decisions: [] } });
    }
    const thread = url.pathname.endsWith("/new") ? next : old;
    return route.fulfill({ json: { thread, items: [], next_cursor: null } });
  });
  await page.goto("./threads/one/ses_same");
  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill("Stay in the original thread");
  stage = "added";
  await page.clock.fastForward(11_000);
  await expect(page.getByRole("link", { name: "Replacement" })).toBeVisible();
  await expect(message).toHaveValue("Stay in the original thread");
  stage = "offline";
  await page.clock.fastForward(2_000);
  await expect(page.getByRole("button", { name: "Retry" }).first()).toBeVisible();
  await expect(page).toHaveURL(/\/threads\/one\/ses_same$/);
  stage = "deleted";
  await page.clock.fastForward(11_000);
  await expect(page).toHaveURL(/\/threads\/one\/new$/);
  await expect(page.getByRole("link", { name: "Shared title" })).toHaveCount(0);
  await expect(message).toHaveValue("");
  await page.goto("./");
  await expect(page).toHaveURL(/\/threads\/one\/new$/);
});

test("forgets a deleted saved thread when its own connection is empty", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("jet-inbox-thread", JSON.stringify({ kind: "ssh", target: "one", thread: "gone" }));
  });
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/targets")) return route.fulfill({ json: { items: targets } });
    if (path.endsWith("/threads"))
      return route.fulfill({ json: { items: path.includes("/two/") ? [summary("two")] : [], next_cursor: null } });
    return route.fulfill({ status: 400, json: { detail: "Thread missing" } });
  });
  await page.goto("./");
  await expect(page).toHaveURL(/\/connections$/);
  await expect(page.getByRole("heading", { name: "Sessions" })).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("jet-inbox-thread"))).toBeNull();
});

test("opens workspace files beside the thread and renders documents safely on narrow screens", async ({ page }) => {
  const md = "# Flight plan\n\nReview the **launch window** and [open the report](report.html).";
  const code = Array.from({length: 12}, (_, i) => "const step_" + i + " = " + i + ";").join("\n");
  const files = {
    "docs/guide.md": {kind: "markdown", language: "Markdown", tokens: [[null, md]]},
    "docs/report.html": {kind: "html", language: "HTML", tokens: [[null, "<h1>Results</h1>"]],
      html: "<h1>Results</h1><script>document.body.textContent = 'unsafe'</script>"},
    "src/launch.zig": {kind: "code", language: "Zig", tokens: [["keyword", "const"], [null, code.slice(5)]]},
  };
  await page.route("**/api/v1/**", route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/targets")) return route.fulfill({ json: { items: [targets[0]] } });
    if (url.pathname.endsWith("/threads")) return route.fulfill({ json: { items: [summary("one")], next_cursor: null } });
    if (url.pathname.endsWith("/activity")) return route.fulfill({json: null});
    if (url.pathname.endsWith("/work/request")) return route.fulfill({json: {
      items: [{id: "edit", kind: "files", state: "done", files: [{path: "src/launch.zig", diff: "+new"}]}],
    }});
    if (url.pathname.endsWith("/threads/ses_same/preview")) {
      const path = url.searchParams.get("path") as keyof typeof files;
      return files[path] ? route.fulfill({json: {path, ...files[path]}}) :
        route.fulfill({status: 400, json: {message: "File not found in this workspace."}});
    }
    return route.fulfill({json: {
      thread: summary("one"),
      items: [
        {id: "prompt", text: "How does the launch sequence work?", role: "user"},
        {id: "reply", role: "assistant", text: "## Launch sequence\n\nRead [the guide](docs/guide.md) and `src/launch.zig:4`. Check missing.md.\n\n```zig\n" + code + "\n```",
          work: {request_id: "request", files_changed: 1, paths: ["src/launch.zig"]}},
      ], next_cursor: null,
    }});
  });
  await page.setViewportSize({width: 1390, height: 860});
  await page.goto("./threads/one/ses_same");
  const panel = page.getByLabel("File preview", {exact: true});
  await page.getByRole("button", {name: "the guide"}).click();
  await expect(panel.locator("strong").last()).toHaveText("launch window");
  await panel.getByRole("button", {name: "Source", exact: true}).click();
  await expect(panel.locator("pre code")).toHaveText(md);
  await page.keyboard.press("Escape");
  await page.getByRole("button", {name: "Reopen file preview"}).click();
  await expect(panel.locator("pre code")).toHaveText(md);
  await panel.getByRole("button", {name: "Preview", exact: true}).click();
  await panel.getByText("open the report").click();
  await expect(page.frameLocator("iframe").locator("h1")).toHaveText("Results");
  await page.getByText("src/launch.zig:4").click();
  await expect(panel.locator("pre code span")).toHaveText("const");
  expect(await page.locator(".reply-code pre").evaluate(n => n.clientHeight)).toBeGreaterThan(240);
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await page.getByRole("button", {name: "Reopen file preview"}).click();
  await expect(panel.getByText("12 lines")).toBeVisible();
  await page.getByText("missing.md").click();
  await expect(panel.getByRole("alert")).toContainText("File not found");
  await page.getByText("1 file changed").click();
  await page.getByRole("button", {name: "src/launch.zig", exact: true}).click();
  await expect(panel.getByText("12 lines")).toBeVisible();
  await page.setViewportSize({width: 390, height: 800});
  await expect(panel).toBeInViewport();
  await panel.getByRole("button", {name: "Collapse file preview"}).click();
  await page.getByText("the guide").click();
  await expect(panel.getByRole("heading")).toHaveText("Flight plan");
  expect(await panel.evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
});

test("shows elapsed work, previews all status themes, and remembers reading preferences", async ({page}) => {
  let state = "running";
  const started_at_ms = Date.now() - 72000;
  await page.route("**/api/v1/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/targets")) return route.fulfill({json:{items:[targets[0]]}});
    if (path.endsWith("/threads")) return route.fulfill({json:{items:[summary("one")], next_cursor:null}});
    if (path.endsWith("/activity")) return route.fulfill({json:{
      state: state === "approval" ? "running" : state, started_at_ms,
      reply:"## Route selection\n\nChecking **destinations** in `route.ts`.",
      decisions:state === "approval" ? [{id:"one",prompt:{title:"Continue?",choices:[]}}] : [],
    }});
    return route.fulfill({json:{thread:summary("one"),items:[],next_cursor:null}});
  });
  await page.goto("./threads/one/ses_same");
  const line = page.locator("button.turn-line");
  await expect(line).toContainText("Working");
  await expect(line.locator("time")).toHaveText(/1:1\d/);
  const frame = () => line.locator("canvas").evaluate(canvas => (canvas as HTMLCanvasElement).toDataURL());
  await expect(line.locator("canvas")).toHaveAttribute("data-scene", "nyan");
  const trail = await line.locator("canvas").evaluate(node => {
    const canvas = node as HTMLCanvasElement;
    const ctx = canvas.getContext("2d")!;
    const red = (x: number) => {
      const column = ctx.getImageData(x, 0, 1, canvas.height).data;
      for(let i = 0; i < column.length; i += 4)
        if (column[i] === 255 && column[i + 1] === 0) return i / 4;
      return -1;
    };
    return [red(40), red(68)];
  });
  expect(trail[0]).toBeGreaterThan(0);
  expect(Math.abs(trail[0] - trail[1])).toEqual(4);
  const initial = await frame();
  await expect.poll(frame).not.toBe(initial);
  await line.click();
  const dialog = page.getByRole("dialog");
  const picker = dialog.getByLabel("Status theme");
  const designs = new Set<string>();
  await dialog.getByRole("switch").click();
  await dialog.getByRole("button", {name:"Increase text size"}).click();
  await dialog.getByRole("button", {name:"Zoom in"}).click();
  for (const id of ["nyan","nyan-bar","heavy","artemis","shuttle","falcon","knight","dolphin","shark","whale"]) {
    await picker.selectOption(id);
    const art = dialog.locator("canvas");
    await expect(art).toHaveAttribute("data-scene",id);
    designs.add(await art.evaluate(canvas => (canvas as HTMLCanvasElement).toDataURL()));
  }
  expect(designs.size).toBe(10);
  await page.reload();
  await expect(line.locator("canvas")).toHaveAttribute("data-scene","whale");
  await expect(page.locator(".coding-markdown")).toHaveCSS("font-size","16px");
  const still = await frame();
  await page.waitForTimeout(300);
  expect(await frame()).toEqual(still);
  await page.setViewportSize({width:380,height:720});
  await line.click();
  await picker.selectOption("plain");
  await dialog.getByRole("button",{name:"Close preferences"}).click();
  await expect(line.locator("canvas")).toHaveCount(0);
  state = "approval";
  await expect(line).toContainText("Needs input");
  state = "idle";
  await expect(line).toHaveCount(0);
});

test("follows Codex activity started outside Jet without duplicate replies or controls", async ({page}) => {
  const started_at_ms = Date.now() - 93000;
  let stage = 0;
  const replies = ["Initial pass", "Reviewing changes", "Ready"];
  await page.route("**/api/v1/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/targets")) return route.fulfill({json:{items:[targets[0]]}});
    if (path.endsWith("/threads")) return route.fulfill({json:{items:[summary("one")],next_cursor:null}});
    if (path.endsWith("/activity")) return route.fulfill({json:stage < 2 ? {
      state:"running", started_at_ms, observed_revision:String(stage), waiting_for_input:stage === 1,
      reply:"", actions:[], decisions:[],
    } : {state:"idle", reply:"", decisions:[]}});
    return route.fulfill({json:{
      thread:summary("one"), next_cursor:null,
      items:[{id:"external", text:replies[stage], role:"assistant"}],
    }});
  });
  await page.goto("./threads/one/ses_same");
  const line = page.locator("button.turn-line");
  await expect(line).toContainText("Working");
  await expect(line.locator("time")).toHaveText(/1:3\d/);
  await expect(page.getByText("Initial pass")).toBeVisible();
  await expect(page.locator(".coding-thread-actions")).toHaveCount(0);
  await page.getByLabel("Message", {exact:true}).fill("a draft for later");
  const send = page.getByRole("button",{name:"Send",exact:true});
  await expect(send).toBeDisabled();
  stage = 1;
  await expect(line).toContainText("Needs input");
  await expect(page.getByText("Reviewing changes")).toBeVisible();
  await expect(page.locator(".coding-message")).toHaveCount(1);
  stage = 2;
  await expect(line).toHaveCount(0);
  await expect(page.getByText("Ready", {exact:true})).toBeVisible();
  await expect(send).toBeEnabled();
  await expect(page.getByLabel("Message", {exact:true})).toHaveValue("a draft for later");
});

test("uses one composer for follow-ups, previews queued text and keeps the next draft", async ({ page }) => {
  const sent: { text: string; key: string }[] = [];
  const answers: { action: string; choice: string }[] = [];
  const started = Date.now() - 45000;
  let delivered = false;
  let finished = false;
  await page.route("**/api/v1/**", route => {
    const path = new URL(route.request().url()).pathname;
    const json = (body: unknown) => route.fulfill({ json: body });
    if (path.endsWith("/targets")) return json({ items: [targets[0]] });
    if (path.endsWith("/threads")) return json({ items: [summary("one")], next_cursor: null });
    if (path.endsWith("/turns")) {
      sent.push(route.request().postDataJSON());
      return json({ state: "running", turn_id: "same" });
    }
    if (path.endsWith("/controls")) {
      answers.push(route.request().postDataJSON());
      return json({ state: "delivered" });
    }
    if (path.includes("/operations/")) return json({ state: finished ? "completed" : "running" });
    if (path.endsWith("/activity")) {
      if (!sent.length || finished) return json({ state: "idle", reply: "", decisions: [] });
      return json({
        state: "running", turn_id: "same", started_at_ms: started,
        actions: ["send", "steer", "interrupt"], reply: delivered ? "Continuing" : "Checking",
        queued_message: delivered ? undefined : sent[1]?.text,
        input_revision: delivered ? sent[1].key : sent[0].key,
        decisions: delivered && !answers.length ? [{
          id: "id", prompt: { title: "Apply?", choices: [{ id: "ok", label: "Approve" }] },
        }] : [],
      });
    }
    return json({
      thread: summary("one"), next_cursor: null,
      items: sent.slice(0, delivered ? 2 : 1).map(item => ({ id: item.key, text: item.text, role: "user" })),
    });
  });
  await page.goto("./threads/one/ses_same");
  const editor = page.getByRole("textbox", { name: "Message", exact: true });
  const send = page.getByRole("button", { name: "Send", exact: true });
  await editor.fill("First message");
  await send.click();
  await expect(page.getByText("Checking")).toBeVisible();
  await expect(editor).toHaveValue("");
  await expect(page.getByRole("button", { name: /Steer|Interrupt/i })).toHaveCount(0);
  await expect(page.getByRole("textbox")).toHaveCount(1);
  await editor.fill("Include tests");
  await expect(send).toBeEnabled();
  await editor.press("Control+Enter");
  await expect(page.locator(".queued-message")).toHaveText("QueuedInclude tests");
  await expect(editor).toHaveValue("");
  expect(sent.map(item => item.text)).toEqual(["First message", "Include tests"]);
  expect(sent[0].key).not.toBe(sent[1].key);
  expect(answers).toHaveLength(0);
  await editor.fill("Keep this draft");
  delivered = true;
  await expect(page.locator(".queued-message")).toHaveCount(0);
  await expect(page.getByText("Include tests", { exact: true })).toHaveCount(1);
  await page.getByRole("button", { name: "Approve" }).click();
  await expect.poll(() => answers).toMatchObject([{ action: "answer", choice: "ok" }]);
  finished = true;
  await expect(page.locator("button.turn-line")).toHaveCount(0);
  await expect(editor).toHaveValue("Keep this draft");
});

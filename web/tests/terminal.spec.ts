import { test, expect } from "@playwright/test";

async function workspace(page: import("@playwright/test").Page, direct = true) {
  const thread = {
    id: "native",
    target: "one",
    title: "Test",
    workspace: "/tmp",
    archived: false,
  };
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const json = path.endsWith("targets")
      ? {
          items: [
            {
              id: "one",
              provider: "codex",
              session_id: "s1",
              direct,
              hostname: "dev",
              account: "test",
              transport: "local",
              connector: { name: "Codex" },
            },
          ],
        }
      : path.endsWith("/activity")
        ? { state: "idle", reply: "", decisions: [] }
        : {
            thread,
            items: path.endsWith("/threads") ? [thread] : [],
            next_cursor: null,
          };
    return route.fulfill({ json });
  });
}

test("browser preview rejects unsafe URLs and isolates embedded sites", async ({
  page,
  context,
}) => {
  await workspace(page);
  const url = "https://preview.example.org/";
  await context.addCookies([{ url, name: "private", value: "secret" }]);
  await page.route(url, async (route) => {
    expect(await route.request().headerValue("cookie")).toBeNull();
    expect(await route.request().headerValue("referer")).toBeNull();
    return route.fulfill({
      contentType: "text/html",
      body: "<h1>Example page</h1>",
    });
  });
  await page.goto("./threads/one/native");
  await page.getByRole("button", { name: "Toggle browser" }).click();
  const address = page.getByLabel("Web address");
  await expect(address).toBeFocused();
  await address.fill("javascript:alert(1)");
  await address.press("Enter");
  await expect(page.getByRole("alert")).toContainText("HTTP");
  await address.fill(url);
  await address.press("Enter");
  await expect(page.frameLocator("iframe").getByRole("heading")).toHaveText(
    "Example page",
  );
  await expect(page.locator("iframe")).toHaveAttribute(
    "sandbox",
    "allow-scripts allow-forms",
  );
  const toggle = page.getByRole("button", { name: "Toggle browser" });
  await toggle.click();
  await expect(address).toBeHidden();
  await toggle.click();
  await expect(address).toBeFocused();
  await expect(address).toHaveValue(url);
  await page.getByRole("button", { name: "Close browser" }).click();
  await expect(page.locator("iframe")).toHaveCount(0);
});

test("threads without a direct login cannot open a shell", async ({ page }) => {
  await workspace(page, false);
  await page.goto("./threads/one/native");
  await expect(
    page.getByRole("button", { name: "Toggle browser" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Toggle terminal" }),
  ).toHaveCount(0);
  await page.keyboard.press("Control+Backquote");
  await expect(page.locator(".xterm")).toHaveCount(0);
});

test("a thread can hide and resize its shell without reconnecting", async ({
  page,
}) => {
  await workspace(page);
  let opened = 0;
  let closed = 0;
  await page.routeWebSocket(
    "**/api/v1/targets/one/threads/native/terminal",
    (socket) => {
      opened++;
      socket.onClose(() => {
        closed++;
      });
      socket.send(JSON.stringify({ type: "ready" }));
      socket.send(Buffer.from("workspace"));
    },
  );
  await page.goto("./threads/one/native");
  const toggle = page.getByRole("button", { name: "Toggle terminal" });
  await toggle.click();
  await expect(page.locator(".xterm-rows")).toContainText("workspace");
  const handle = page.getByRole("separator", { name: "Resize terminal" });
  await handle.press("ArrowUp");
  await expect(handle).toHaveAttribute("aria-valuenow", "40");
  await page.getByRole("button", { name: "Hide terminal" }).click();
  await expect(page.locator(".xterm")).toBeHidden();
  await expect(page.getByLabel("Message", { exact: true })).toBeFocused();
  await page.keyboard.press("Control+Backquote");
  await expect(page.locator(".xterm")).toBeVisible();
  await expect(page.locator(".xterm-helper-textarea")).toBeFocused();
  expect(opened).toBe(1);
  await page.getByRole("button", { name: "End shell" }).click();
  await expect(page.getByLabel("Message", { exact: true })).toBeFocused();
  await expect.poll(() => closed).toBe(1);
});

test("a slow terminal connection leaves the composer focused", async ({
  page,
}) => {
  await workspace(page);
  let ready: (() => void) | undefined;
  await page.routeWebSocket(
    "**/api/v1/targets/one/threads/native/terminal",
    (socket) => {
      ready = () => socket.send(JSON.stringify({ type: "ready" }));
    },
  );
  await page.goto("./threads/one/native");
  await page.getByRole("button", { name: "Toggle terminal" }).click();
  await expect.poll(() => !!ready).toBe(true);
  const message = page.getByLabel("Message", { exact: true });
  await message.focus();
  ready!();
  await expect(page.getByText("Connecting…")).toHaveCount(0);
  await expect(message).toBeFocused();
});

test("terminal exchanges binary input, streams output and resizes", async ({
  page,
}) => {
  const received: Buffer[] = [];
  const sizes: { cols: number; rows: number }[] = [];
  let disconnected = false;
  await page.routeWebSocket(
    "**/api/v1/targets/one/threads/native/terminal",
    (socket) => {
      socket.onMessage((data) => {
        if (typeof data === "string") sizes.push(JSON.parse(data));
        else received.push(data);
      });
      socket.onClose((code, reason) => {
        disconnected = true;
        if (code === 1000) void socket.close({ code, reason });
      });
      socket.send(JSON.stringify({ type: "ready" }));
      socket.send(Buffer.from("hello\r\n"));
    },
  );
  await page.goto("./panels/terminal/one/native");
  await expect(page.getByRole("region", { name: "Terminal" })).toBeVisible();
  await expect(page.locator(".xterm-rows")).toContainText("hello");
  await page.keyboard.type("pwd");
  await page.keyboard.press("Enter");
  await expect.poll(() => Buffer.concat(received).toString()).toBe("pwd\r");
  await page.setViewportSize({ width: 660, height: 390 });
  await expect.poll(() => sizes.length).toBeGreaterThan(1);
  expect(sizes.at(-1)!.cols).toBeLessThan(sizes[0].cols);
  await page.getByRole("button", { name: "End shell" }).click();
  await expect.poll(() => disconnected).toBe(true);
  await expect(page.getByRole("status")).toHaveText("Shell closed");
  disconnected = false;
  await page.getByRole("button", { name: "New shell" }).click();
  await expect(page.locator(".xterm-rows")).toContainText("hello");
  await page.goto("about:blank");
  await expect.poll(() => disconnected).toBe(true);
});

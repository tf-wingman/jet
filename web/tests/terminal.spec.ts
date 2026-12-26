import { test, expect } from "@playwright/test";

test("a thread can hide and resize its shell without reconnecting", async ({
  page,
}) => {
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
  await toggle.click();
  await expect(page.locator(".xterm")).toBeVisible();
  expect(opened).toBe(1);
  await page.getByRole("button", { name: "End shell" }).click();
  await expect.poll(() => closed).toBe(1);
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
      socket.onClose(() => {
        disconnected = true;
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
  await page.goto("about:blank");
  await expect.poll(() => disconnected).toBe(true);
});

import { test, expect } from "@playwright/test";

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

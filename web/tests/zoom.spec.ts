import { test, expect } from "@playwright/test";

test("zoom persists, clamps and resets", async ({ page }) => {
  await page.goto(".");
  await page.keyboard.press("Control+=");
  await expect(page.locator("html")).toHaveCSS("zoom", "1.1");
  await page.reload();
  await expect(page.locator("html")).toHaveCSS("zoom", "1.1");
  for (let i = 0; i < 20; i++) await page.keyboard.press("Control+-");
  await expect(page.locator("html")).toHaveCSS("zoom", "0.5");
  await page.keyboard.press("Control+0");
  await expect(page.locator("html")).toHaveCSS("zoom", "1");
});

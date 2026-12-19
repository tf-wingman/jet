import { test, expect } from "@playwright/test";

test("product rename preserves browser state without restoring cleared drafts", async ({ page }) => {
  await page.goto(".");
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem("air-command-zoom", "130");
    localStorage.setItem("air-command-coding-theme", "solarized-dark");
    sessionStorage.setItem("air-command-ssh-draft:example", "Unsent prompt");
    sessionStorage.setItem("air-command-reading:example", "closed");
    sessionStorage.setItem("jet-reading:example", "open");
  });
  await page.reload();
  await expect(page).toHaveTitle("Jet");
  await expect(page.locator("html")).toHaveCSS("zoom", "1.3");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "solarized-dark");
  expect(await page.evaluate(() => ({
    draft: sessionStorage.getItem("jet-ssh-draft:example"),
    position: sessionStorage.getItem("jet-reading:example"),
  }))).toEqual({ draft: "Unsent prompt", position: "open" });
  await page.evaluate(() => sessionStorage.removeItem("jet-ssh-draft:example"));
  await page.reload();
  expect(await page.evaluate(() => sessionStorage.getItem("jet-ssh-draft:example"))).toBeNull();
});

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

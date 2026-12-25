import { expect, test, type Page } from "@playwright/test";

async function workspace(page: Page, running: boolean) {
  const commands: { name: string; key: string; text: string }[] = [];
  const sends: string[] = [];
  const thread = {
    target: "one",
    title: "Parent",
    id: "initial",
    workspace: "/project",
    archived: false,
  };
  const fork = { ...thread, id: "branch", title: "My branch" };
  const target = {
    id: "one",
    label: "Office",
    hostname: "atlas",
    account: "dev",
    connector: { id: "codex", name: "Codex" },
    active_route: "local",
    transport: "local",
  };
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const json = (json: unknown) => route.fulfill({ json });
    if (url.pathname.endsWith("/targets")) return json({ items: [target] });
    if (url.pathname.endsWith("/threads"))
      return json({
        items: commands.some((v) => v.name === "fork")
          ? [fork, thread]
          : [thread],
        next_cursor: null,
      });
    if (url.pathname.endsWith("/activity"))
      return json({
        state: running ? "running" : "idle",
        actions: running ? [] : ["send"],
        reply: "",
        decisions: [],
      });
    if (url.pathname.endsWith("/commands")) {
      const input = route.request().postDataJSON();
      commands.push(input);
      if (input.name === "btw")
        return json({ answer: "Here is a **private answer**." });
      if (input.name === "fork") return json({ thread: fork });
      return json({ message: "Compaction requested." });
    }
    if (url.pathname.endsWith("/turns")) {
      sends.push(route.request().postDataJSON().text);
      return json({ state: "completed" });
    }
    return json({
      thread: url.pathname.endsWith("/branch") ? fork : thread,
      context: { used: 2048, limit: 8192 },
      items: [{ id: "entry", role: "assistant", text: "Original thread" }],
      next_cursor: null,
    });
  });
  await page.goto("./threads/one/initial");
  await expect(page.getByText("Original thread")).toBeVisible();
  return {
    commands,
    sends,
    editor: page.getByLabel("Message", { exact: true }),
  };
}

test("a side question renders in its own panel while the parent is running, then a fork opens the new thread", async ({
  page,
}) => {
  const { editor, sends, commands } = await workspace(page, true);
  await expect(
    page.getByRole("img", { name: /context tokens used/ }),
  ).toHaveText("25%");
  await page.getByRole("button", { name: "Thread commands" }).click();
  const menu = page.getByRole("listbox", { name: "Thread commands" });
  await expect(menu.getByRole("option")).toHaveCount(3);
  await editor.press("ArrowDown");
  await expect(menu.getByRole("option", { selected: true })).toContainText(
    "/fork",
  );
  await editor.press("ArrowUp");
  await editor.press("Tab");
  await expect(editor).toHaveValue("/btw ");
  await editor.pressSequentially("Will this change anything?");
  await editor.press("Control+Enter");
  const panel = page.getByRole("region", { name: "Command result" });
  await expect(panel.locator("strong").last()).toHaveText("private answer");
  await expect(page.locator(".coding-messages")).not.toContainText(
    "private answer",
  );
  await expect(page.locator(".turn-line")).toBeVisible();
  await page.getByRole("button", { name: "Dismiss result" }).click();
  await expect(editor).toHaveValue("");
  await editor.fill("/compact");
  await expect(
    page.getByRole("button", { name: "Compact", exact: true }),
  ).toBeDisabled();
  await editor.fill("/fork");
  await editor.press("Enter");
  await expect(page).toHaveURL(/\/one\/branch$/);
  await expect(page.getByRole("heading", { name: "My branch" })).toBeVisible();
  expect(commands.map((item) => [item.name, item.text])).toEqual([
    ["btw", "Will this change anything?"],
    ["fork", ""],
  ]);
  expect(sends).toEqual([]);
});

test("compacts only an idle thread and keeps ordinary text and paths in the send flow", async ({
  page,
}) => {
  const { editor, sends, commands } = await workspace(page, false);
  await editor.fill("/compact now");
  await expect(page.getByText("/compact takes no arguments.")).toBeVisible();
  await editor.fill("/comp");
  await editor.press("Tab");
  await expect(editor).toHaveValue("/compact ");
  await editor.press("Enter");
  await expect(page.getByText("Compaction requested.")).toBeVisible();
  expect(commands.map((item) => item.name)).toEqual(["compact"]);
  await editor.fill("/src/main.rs has an error");
  await editor.press("Control+Enter");
  await expect.poll(() => sends).toEqual(["/src/main.rs has an error"]);
});

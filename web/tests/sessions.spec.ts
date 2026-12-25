import { expect, test } from "@playwright/test";

const owner = {
  id: "one",
  session_id: "fixed-id",
  provider: "codex",
  connector: { id: "codex", name: "Codex" },
  label: "Development",
  hostname: "atlas",
  account: "dev",
  transport: "local",
  active_route: "local",
};
const code = "jet1.sample-key";
const servers = ["https://primary.example.org", "https://backup.example.org"];

test("edits routes, cancels a one-use code and revokes a device from the owner session", async ({
  page,
}) => {
  let saved: string[] = [];
  let pending: string | null = null;
  let devices = [{ id: "second", name: "My laptop" }];
  await page.route("**/api/v1/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const json = (json: unknown) => route.fulfill({ json });
    if (path.endsWith("/targets"))
      return json({ items: [{ ...owner, servers: saved }] });
    if (path.endsWith("/routes")) {
      expect(request.method()).toBe("PUT");
      saved = request.postDataJSON().servers;
      return json({ ...owner, servers: saved });
    }
    if (path.endsWith("/access"))
      return json({ pending, devices, online: saved });
    if (path.endsWith("/invite")) {
      pending = "ticket";
      return json({ code, device: pending, expires_in: 600 });
    }
    if (request.method() === "DELETE") {
      if (path.endsWith("/devices/ticket")) pending = null;
      if (path.endsWith("/devices/second")) devices = [];
      return json({ revoked: true });
    }
    return json({ items: [], next_cursor: null });
  });
  await page.goto("./connections");
  await page.getByRole("button", { name: /Session settings for/ }).click();
  await page.getByLabel("Jet Servers").fill(servers.join("\n"));
  await page.getByRole("button", { name: "Save routes" }).click();
  await expect(page.getByText("Online", { exact: true })).toHaveCount(2);
  expect(saved).toEqual(servers);
  await page.getByRole("button", { name: "Create pairing code" }).click();
  const ticket = page.getByLabel("One-time pairing code");
  await expect(ticket).toHaveValue(code);
  await page.getByRole("button", { name: "Cancel code" }).click();
  await expect(ticket).toHaveCount(0);
  await page.getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText("My laptop")).toHaveCount(0);
  expect(devices).toHaveLength(0);
});

test("pairs by code and discovers native threads without storing credentials in the browser", async ({
  page,
}) => {
  let paired = false;
  const target = {
    ...owner,
    transport: "paired",
    servers,
    active_route: servers[0],
  };
  await page.route("**/api/v1/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const json = (json: unknown) => route.fulfill({ json });
    if (path.endsWith("/pair")) {
      expect(request.postDataJSON()).toEqual({
        code,
        name: "Laptop",
        ssh_alias: "dev@atlas",
      });
      paired = true;
      return json(target);
    }
    if (path.endsWith("/targets"))
      return json({ items: paired ? [target] : [] });
    if (path.endsWith("/threads"))
      return json({
        items: [
          {
            id: "alpha",
            target: "one",
            title: "Native conversation",
            workspace: "/src",
          },
        ],
        next_cursor: null,
      });
    return json({ items: [] });
  });
  await page.goto("./connections");
  await page.getByRole("button", { name: "Connect a tool" }).click();
  await page.getByRole("button", { name: "Pair", exact: true }).click();
  await page.getByLabel("Pairing code").fill(code);
  await page.getByLabel("This device’s name").fill("Laptop");
  await page.getByLabel("SSH host or alias").fill("dev@atlas");
  await page.getByRole("button", { name: "Pair session" }).click();
  const session = page.getByRole("region", { name: "dev@atlas:Codex" });
  await expect(session).toContainText("Jet Server");
  await expect(session.getByRole("link")).toHaveText("Native conversation");
  expect(
    await page.evaluate(() => JSON.stringify([localStorage, sessionStorage])),
  ).not.toContain(code);
  expect(page.url()).not.toContain(code);
});

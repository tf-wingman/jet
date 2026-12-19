import { mkdtempDisposableSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { build, preview } from "vite";

export default async function setup({ projects }) {
  const url = new URL(projects[0].use.baseURL);
  const output = mkdtempDisposableSync(join(tmpdir(), "jet-web-test-"));
  const config = {
    base: url.pathname,
    build: { outDir: output.path, emptyOutDir: false },
    preview: { host: url.hostname, port: Number(url.port), strictPort: true },
    logLevel: "warn",
  };
  try {
    await build(config);
    const server = await preview(config);
    return () => server.close().finally(output.remove);
  } catch (error) {
    output.remove();
    throw error;
  }
}

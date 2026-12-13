import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: process.env.AIR_COMMAND_WEB_BASE || "/",
  server: { host: "127.0.0.1" },
  plugins: [react()],
});

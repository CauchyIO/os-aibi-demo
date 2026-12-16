import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// One build per bank against the shared UI: VITE_BANK_PROFILE names the app folder, src/apps/<bank>/,
// whose ui/ is the Vite root (index.html, main.tsx, skin, public/) and whose dist/ receives the build
// that its app serves. Locally the API listens on 8000 (as a Databricks App does) and Vite proxies
// /api and /reports to it.
const bank = process.env["VITE_BANK_PROFILE"] ?? "";
const appDir = fileURLToPath(new URL(`./apps/${bank}/`, import.meta.url));
if (!bank || !existsSync(`${appDir}profile.json`)) {
  throw new Error(`VITE_BANK_PROFILE must name a folder under src/apps/ with a profile.json; got "${bank}"`);
}
const profile = JSON.parse(readFileSync(`${appDir}profile.json`, "utf-8")) as { devPort: number };
const srcDir = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  root: `${appDir}ui`,
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./ui", import.meta.url)) },
  },
  server: {
    port: profile.devPort,
    strictPort: true,
    // the bank's ui/ is the root; the shared UI and the bank's profile.json sit beside it under src/
    fs: { allow: [srcDir] },
    proxy: {
      "/api": "http://localhost:8000",
      "/reports": "http://localhost:8000",
    },
  },
  build: { outDir: `${appDir}dist`, emptyOutDir: true },
});

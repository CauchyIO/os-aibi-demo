import { defineConfig } from "vitest/config";
import { fileURLToPath } from "node:url";

// Client unit tests sit beside the sources they test (src/ui, src/apps/<bank>/ui): Node resolves
// react and the other packages from src/node_modules only for files under src/. None exist today.
export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./ui", import.meta.url)) },
  },
  test: {
    include: ["ui/**/*.test.{ts,tsx}", "apps/*/ui/**/*.test.{ts,tsx}"],
    exclude: ["**/node_modules/**", "apps/*/dist/**"],
    environment: "node",
    // AppKit's UI imports its chart library without file extensions, which Node's ESM loader refuses;
    // inlined, Vite resolves them, so a test can render the real components (the sidebar, CAU-2212)
    server: { deps: { inline: ["@databricks/appkit-ui"] } },
    // tests never call a model: rules and the curated list only
    env: { MODEL_PROVIDER: "none" },
  },
});

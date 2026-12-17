import { defineConfig } from "vitest/config";

// Apart from vite.config.ts, because the Start plugin is only needed for the real app.
export default defineConfig({
  resolve: { tsconfigPaths: true },
  test: { include: ["tests/**/*.test.ts"] },
});

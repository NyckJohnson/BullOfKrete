import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.BULL_API_URL;

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: api
      ? {
          "/api": {
            target: api,
            changeOrigin: true,
            rewrite: (path) => path.replace(/^\/api/, ""),
          },
        }
      : undefined,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["tests/setup.ts"],
    include: ["tests/**/*.test.ts", "tests/**/*.test.tsx"],
  },
});

import { execFileSync } from "node:child_process";
import { defineConfig, devices } from "@playwright/test";

const pickPort =
  "const s=require('node:net').createServer();" +
  "s.listen(0,'127.0.0.1',()=>{process.stdout.write(String(s.address().port));s.close();});";
process.env.PREVIEW_PORT ??= execFileSync(process.execPath, ["-e", pickPort], {
  encoding: "utf8",
}).trim();
const url = `http://127.0.0.1:${process.env.PREVIEW_PORT}`;

export default defineConfig({
  testDir: "tests/journey",
  testMatch: "**/*.spec.ts",
  forbidOnly: true,
  retries: 0,
  use: { baseURL: url, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npx --no-install vite preview --host 127.0.0.1 --port ${process.env.PREVIEW_PORT} --strictPort`,
    url,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});

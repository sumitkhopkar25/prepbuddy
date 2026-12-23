import { randomBytes } from "node:crypto";
import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:3167";
const backend = "http://127.0.0.1:3168";
process.env.PREPBUDDY_E2E_SECRET ??= randomBytes(32).toString("hex");

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  use: { baseURL },
  webServer: [
    { command: "node tests/backend.mjs", url: `${backend}/health` },
    {
      command: "npm run start -- --hostname 127.0.0.1 --port 3167",
      url: baseURL,
      env: {
        APP_BASE_URL: baseURL,
        PREPBUDDY_API_URL: backend,
        AUTH0_DOMAIN: "auth.prepbuddy.test",
        AUTH0_CLIENT_ID: "playwright",
        AUTH0_CLIENT_SECRET: "test-only-client-secret",
        AUTH0_SECRET: process.env.PREPBUDDY_E2E_SECRET,
        AUTH0_AUDIENCE: "https://api.prepbuddy.test",
        NEXT_TELEMETRY_DISABLED: "1",
      },
    },
  ],
});
